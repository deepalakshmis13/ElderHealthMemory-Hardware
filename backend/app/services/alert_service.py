"""In-app alerts (Phase 3 missed doses; Phase 6 all other types and the lifecycle).

Visibility, computed per viewer from memberships:

| type                         | managing caretaker | guardian needs                       | guardian sees              |
|------------------------------|--------------------|--------------------------------------|----------------------------|
| missed_dose                  | full               | receive_alerts                       | medicine name only with view_medications |
| low_adherence                | full               | receive_alerts + view_adherence      | counts                     |
| device_offline/clock/battery | full               | never (device care is the caretaker's) | -                        |
| wellbeing, help_request      | full (incl. the patient's help note) | receive_alerts + view_mood | generic text, no notes or evidence |

The patient's own account gets no alerts. Journal text is never used in any alert.

Lifecycle: `status` is shared (open -> acknowledged -> resolved | dismissed) and only a
managing caretaker changes it; "read" is per user. A help request cannot be dismissed,
only resolved. Wellbeing alerts and wellbeing prompts (Phase 8) stay in step: resolving one
marks the other reviewed.
"""

import logging
import secrets
from datetime import datetime, timedelta

from beanie import PydanticObjectId
from beanie.operators import In
from fastapi import status
from pymongo.errors import DuplicateKeyError

from app.config import Settings, get_settings
from app.core.errors import AppError
from app.core.permissions import can_manage, membership_allows
from app.core.time import utcnow
from app.models.alert import ACTIVE_STATUSES, Alert, AlertAck, AlertSeverity, AlertStatus, AlertType
from app.models.device import Device, DeviceStatus
from app.models.dose import DoseRecord, DoseStatus
from app.models.patient import Patient
from app.models.patient_membership import MembershipRole, MembershipStatus, PatientMembership, Permission
from app.models.user import User
from app.models.wellbeing import FlagSeverity, FlagStatus, WellbeingFlag
from app.schemas.alerts import AlertNote, AlertOut, AlertSummary
from app.services import audit

logger = logging.getLogger(__name__)

DEVICE_TYPES = {AlertType.DEVICE_OFFLINE, AlertType.DEVICE_CLOCK, AlertType.DEVICE_BATTERY}
WELLBEING_TYPES = {AlertType.WELLBEING, AlertType.HELP_REQUEST}


# ================================================================ creating


async def create_missed_dose_alert(dose: DoseRecord) -> None:
    alert = Alert(
        patient_id=dose.patient_id,
        type=AlertType.MISSED_DOSE,
        severity=AlertSeverity.WARNING,
        dedupe_key=f"missed|{dose.dose_key}",
        dose_id=dose.id,
        local_date=dose.local_date.isoformat(),
        local_time=dose.local_time,
        medication_name=dose.medication_name,
    )
    try:
        await alert.insert()
    except DuplicateKeyError:
        pass  # one alert per missed dose


async def raise_condition(patient_id: PydanticObjectId, type_: AlertType, severity: AlertSeverity, active_key: str,
                          facts: dict, device_id: PydanticObjectId | None = None) -> bool:
    """One unresolved alert per ongoing condition. Returns True if a new alert was created."""
    try:
        await Alert(patient_id=patient_id, type=type_, severity=severity, active_key=active_key,
                    dedupe_key=f"{active_key}|{utcnow().isoformat()}|{secrets.token_hex(4)}",
                    device_id=device_id, facts=facts).insert()
        logger.info("alert raised type=%s patient=%s", type_.value, patient_id)
        return True
    except DuplicateKeyError:
        return False  # already open for this condition


async def auto_resolve(active_key: str, note: str) -> None:
    now = utcnow()
    await Alert.get_pymongo_collection().update_many(
        {"active_key": active_key, "status": {"$in": [s.value for s in ACTIVE_STATUSES]}},
        {"$set": {"status": AlertStatus.RESOLVED.value, "resolved_at": now, "resolved_by": None,
                  "resolution_note": note, "active_key": None, "updated_at": now}},
    )


async def from_wellbeing_flag(flag: WellbeingFlag) -> None:
    """Called when Phase 8 raises a prompt (rules W1-W3 or a help request)."""
    help_ = flag.rule_id == "HELP"
    try:
        await Alert(
            patient_id=flag.patient_id,
            type=AlertType.HELP_REQUEST if help_ else AlertType.WELLBEING,
            severity=AlertSeverity.URGENT if flag.severity == FlagSeverity.URGENT else AlertSeverity.WARNING,
            dedupe_key=f"flag|{flag.id}", flag_id=flag.id,
            facts={"rule_id": flag.rule_id, "title": flag.title, "explanation": flag.explanation,
                   "evidence": [e.detail for e in flag.evidence]},
        ).insert()
    except DuplicateKeyError:
        pass


async def on_flag_reviewed(flag: WellbeingFlag, user: User, note: str | None) -> None:
    now = utcnow()
    await Alert.get_pymongo_collection().update_many(
        {"flag_id": flag.id, "status": {"$in": [s.value for s in ACTIVE_STATUSES]}},
        {"$set": {"status": AlertStatus.RESOLVED.value, "resolved_at": now, "resolved_by": user.id,
                  "resolution_note": note or "Reviewed on the wellbeing page", "updated_at": now}},
    )


async def migrate_legacy() -> int:
    """Phase 3 alerts have no `status`: treat them as open. Idempotent; run at startup."""
    res = await Alert.get_pymongo_collection().update_many(
        {"status": {"$exists": False}}, [{"$set": {"status": AlertStatus.OPEN.value, "updated_at": "$created_at"}}])
    if res.modified_count:
        logger.info("Migrated %s Phase 3 alerts to the Phase 6 lifecycle", res.modified_count)
    return res.modified_count


# ================================================================ rules (background job)


async def check_devices(now: datetime | None = None, settings: Settings | None = None) -> None:
    now = now or utcnow()
    settings = settings or get_settings()
    for d in await Device.find(Device.status == DeviceStatus.PAIRED).to_list():
        if d.patient_id is None:
            continue
        key = str(d.id)
        name = d.label or d.device_uid
        if d.last_seen_at is None:
            continue  # never connected: shown on the devices page, not an alert
        offline = now - d.last_seen_at > timedelta(minutes=settings.device_offline_minutes)
        if offline:
            await raise_condition(d.patient_id, AlertType.DEVICE_OFFLINE, AlertSeverity.WARNING, f"device_offline|{key}",
                                  {"device": name, "last_seen_at": d.last_seen_at.isoformat(),
                                   "minutes": settings.device_offline_minutes}, device_id=d.id)
            continue  # clock / battery facts are stale while offline
        await auto_resolve(f"device_offline|{key}", "The device is connected again.")
        hb = d.last_heartbeat
        if hb is None:
            continue
        if not hb.time_valid:
            await raise_condition(d.patient_id, AlertType.DEVICE_CLOCK, AlertSeverity.WARNING, f"device_clock|{key}",
                                  {"device": name}, device_id=d.id)
        else:
            await auto_resolve(f"device_clock|{key}", "The device clock is set again.")
        if hb.battery_pct is not None:
            if hb.battery_pct <= settings.alert_battery_low_pct:
                await raise_condition(d.patient_id, AlertType.DEVICE_BATTERY, AlertSeverity.INFO, f"device_battery|{key}",
                                      {"device": name, "battery_pct": hb.battery_pct}, device_id=d.id)
            elif hb.battery_pct >= settings.alert_battery_low_pct + 10:
                await auto_resolve(f"device_battery|{key}", "The battery level is back up.")


async def check_adherence(now: datetime | None = None, settings: Settings | None = None,
                          patient_ids: list[PydanticObjectId] | None = None) -> None:
    now = now or utcnow()
    settings = settings or get_settings()
    since = now - timedelta(days=settings.alert_adherence_window_days)
    decided = [DoseStatus.TAKEN, DoseStatus.SKIPPED, DoseStatus.MISSED]
    q = [DoseRecord.scheduled_at >= since, DoseRecord.scheduled_at <= now, In(DoseRecord.status, decided)]
    if patient_ids is not None:
        q.append(In(DoseRecord.patient_id, patient_ids))
    counts: dict[PydanticObjectId, list[int]] = {}
    for d in await DoseRecord.find(*q).to_list():
        c = counts.setdefault(d.patient_id, [0, 0])
        c[1] += 1
        c[0] += d.status == DoseStatus.TAKEN
    for pid, (taken, total) in counts.items():
        pct = round(100 * taken / total)
        key = f"low_adherence|{pid}"
        if total >= settings.alert_adherence_min_doses and pct < settings.alert_adherence_low_pct:
            await raise_condition(pid, AlertType.LOW_ADHERENCE, AlertSeverity.WARNING, key,
                                  {"taken": taken, "total": total, "pct": pct, "days": settings.alert_adherence_window_days})
        elif pct >= settings.alert_adherence_ok_pct:
            await auto_resolve(key, f"{pct}% of doses taken in the last {settings.alert_adherence_window_days} days.")


async def run_checks(now: datetime | None = None) -> None:
    """One pass for all patients (called by the background job after doses are updated)."""
    from app.services import wellbeing_service  # local import: wellbeing_service imports this module

    now = now or utcnow()
    for step in (check_devices, check_adherence):
        try:
            await step(now)
        except Exception:  # noqa: BLE001 - one failing rule must not stop the others
            logger.exception("Alert check %s failed", step.__name__)
    selves = await PatientMembership.find(PatientMembership.role == MembershipRole.SELF,
                                          PatientMembership.status == MembershipStatus.ACTIVE).to_list()
    for pid in {m.patient_id for m in selves}:
        try:
            await wellbeing_service.evaluate_rules(pid, now)
        except Exception:  # noqa: BLE001
            logger.exception("Wellbeing rules failed for patient %s", pid)


# ================================================================ reading


class _Access:
    def __init__(self, manager: bool, m: PatientMembership | None):
        self.manager = manager
        self.m = m

    def allows(self, p: Permission) -> bool:
        return self.manager or (self.m is not None and membership_allows(self.m, p))


async def _access(user: User) -> dict[PydanticObjectId, _Access]:
    memberships = await PatientMembership.find(
        PatientMembership.user_id == user.id, PatientMembership.status == MembershipStatus.ACTIVE
    ).to_list()
    out: dict[PydanticObjectId, _Access] = {}
    for m in memberships:
        if can_manage(user, m):
            out[m.patient_id] = _Access(True, m)
        elif m.role == MembershipRole.GUARDIAN and membership_allows(m, Permission.RECEIVE_ALERTS):
            out[m.patient_id] = _Access(False, m)
    return out


def _may_see(a: Alert, acc: _Access) -> bool:
    if acc.manager:
        return True
    if a.type in DEVICE_TYPES:
        return False
    if a.type == AlertType.LOW_ADHERENCE:
        return acc.allows(Permission.VIEW_ADHERENCE)
    if a.type in WELLBEING_TYPES:
        return acc.allows(Permission.VIEW_MOOD)
    return True  # missed dose: receive_alerts is enough (medicine hidden below)


def _read(a: Alert, user: User) -> bool:
    return any(x.user_id == user.id for x in a.read_by) or any(x.user_id == user.id for x in a.acknowledged_by)


def _when(iso: str | None) -> str:
    if not iso:
        return "a while ago"
    return datetime.fromisoformat(iso).strftime("%d %b %H:%M UTC")


def _render(a: Alert, acc: _Access, name: str, dose: DoseRecord | None) -> tuple[str, str]:
    f = a.facts
    if a.type == AlertType.MISSED_DOSE:
        med = a.medication_name if acc.allows(Permission.VIEW_MEDICATIONS) and a.medication_name else "a scheduled medicine"
        msg = f"{name}'s {a.local_time} dose of {med} on {a.local_date} was not recorded as taken or skipped."
        if dose is not None and dose.status.value in ("taken", "skipped"):
            msg += f" It was later reported {dose.status.value}."
        elif dose is not None and dose.status.value == "acknowledged":
            msg += " The reminder was later acknowledged on the device (this does not confirm it was taken)."
        return "Missed dose", msg
    if a.type == AlertType.LOW_ADHERENCE:
        return "Doses often missed", (f"{name} took {f['taken']} of {f['total']} decided doses ({f['pct']}%) in the last "
                                      f"{f['days']} days. A check-in about the medicine routine may help.")
    if a.type == AlertType.DEVICE_OFFLINE:
        return "Reminder device offline", (f"{name}'s reminder device “{f['device']}” has not connected for over "
                                           f"{f['minutes']} minutes (last contact {_when(f.get('last_seen_at'))}). "
                                           "Reminders already on the device still play; new changes will not reach it.")
    if a.type == AlertType.DEVICE_CLOCK:
        return "Device clock not set", (f"{name}'s reminder device “{f['device']}” reports that its clock is not set. "
                                        "Reminders may not ring at the right time until it reconnects to Wi-Fi.")
    if a.type == AlertType.DEVICE_BATTERY:
        return "Device battery low", f"{name}'s reminder device “{f['device']}” reports {f['battery_pct']}% battery."
    if a.type == AlertType.HELP_REQUEST:
        if acc.manager:
            detail = f" {f['evidence'][0]}." if f.get("evidence") else ""
            return "Asked to talk to someone", f"{name} pressed “I need to talk to someone”.{detail} Please contact them soon."
        return "Asked to talk to someone", f"{name} asked to talk to someone. The caretaker has been told; a call from you may help too."
    if a.type == AlertType.WELLBEING:
        if acc.manager:
            return f.get("title", "Wellbeing check-in"), f.get("explanation", "")
        return "Wellbeing check-in suggested", (f"{name} may appreciate a friendly call or visit. "
                                                 "This is a gentle prompt, not a diagnosis.")
    return a.type.value, ""


def _link(a: Alert, acc: _Access) -> str | None:
    base = "/caretaker" if acc.manager else "/guardian"
    if a.type in DEVICE_TYPES:
        return "/caretaker/devices"
    if a.type in WELLBEING_TYPES:
        return f"{base}/patients/{a.patient_id}/wellbeing"
    if a.type in (AlertType.MISSED_DOSE, AlertType.LOW_ADHERENCE):
        return f"/caretaker/patients/{a.patient_id}/medications" if acc.manager else f"/guardian/patients/{a.patient_id}"
    return None


def _actions(a: Alert, acc: _Access, user: User) -> list[str]:
    out = [] if _read(a, user) else ["read"]
    if acc.manager and a.status in ACTIVE_STATUSES:
        if a.status == AlertStatus.OPEN:
            out.append("acknowledge")
        out.append("resolve")
        if a.type != AlertType.HELP_REQUEST:
            out.append("dismiss")
    return out


async def _visible(user: User, statuses: list[str] | None, patient_id: PydanticObjectId | None,
                   limit: int) -> tuple[list[Alert], dict[PydanticObjectId, _Access]]:
    access = await _access(user)
    pids = [p for p in access if patient_id is None or p == patient_id]
    if not pids:
        return [], access
    q = [In(Alert.patient_id, pids)]
    if statuses is not None:
        q.append(In(Alert.status, statuses))
    rows = await Alert.find(*q).sort("-created_at").limit(500).to_list()
    return [a for a in rows if _may_see(a, access[a.patient_id])][:limit], access


STATUS_FILTERS = {
    "active": [s.value for s in ACTIVE_STATUSES],
    "closed": [AlertStatus.RESOLVED.value, AlertStatus.DISMISSED.value],
    "all": None,
}


async def list_alerts(user: User, status_filter: str = "active", patient_id: PydanticObjectId | None = None,
                      limit: int = 100) -> list[AlertOut]:
    rows, access = await _visible(user, STATUS_FILTERS[status_filter], patient_id, limit)
    patients = {p.id: p for p in await Patient.find(In(Patient.id, list({a.patient_id for a in rows}))).to_list()}
    doses = {d.id: d for d in await DoseRecord.find(In(DoseRecord.id, [a.dose_id for a in rows if a.dose_id])).to_list()}
    ackers = {u.id: u for u in await User.find(In(User.id, [a.acknowledged_user for a in rows if a.acknowledged_user])).to_list()}
    # urgent first, then unread, then newest
    rows.sort(key=lambda a: (a.status not in ACTIVE_STATUSES, a.severity != AlertSeverity.URGENT, _read(a, user),
                             -a.created_at.timestamp()))
    out = []
    for a in rows:
        acc = access[a.patient_id]
        name = patients[a.patient_id].full_name if a.patient_id in patients else "Patient"
        title, msg = _render(a, acc, name, doses.get(a.dose_id) if a.dose_id else None)
        acker = ackers.get(a.acknowledged_user) if a.acknowledged_user else None
        read = _read(a, user)
        out.append(AlertOut(
            id=str(a.id), patient_id=str(a.patient_id), patient_name=name, type=a.type.value,
            severity=a.severity.value, title=title, message=msg, status=a.status.value, read=read, acknowledged=read,
            acknowledged_by_name=acker.name if acker else None, acknowledged_at=a.acknowledged_at,
            resolved_at=a.resolved_at, resolved_automatically=a.resolved_at is not None and a.resolved_by is None,
            resolution_note=a.resolution_note if acc.manager else None,
            local_date=a.local_date, local_time=a.local_time, created_at=a.created_at, updated_at=a.updated_at,
            actions=_actions(a, acc, user), link=_link(a, acc),
        ))
    return out


async def summary(user: User) -> AlertSummary:
    rows, _ = await _visible(user, STATUS_FILTERS["active"], None, 500)
    return AlertSummary(unread=sum(1 for a in rows if not _read(a, user)), active=len(rows),
                        urgent_active=sum(1 for a in rows if a.severity == AlertSeverity.URGENT))


# ================================================================ actions


async def _get_visible(user: User, alert_id: PydanticObjectId) -> tuple[Alert, _Access]:
    alert = await Alert.get(alert_id)
    access = await _access(user)
    acc = access.get(alert.patient_id) if alert else None
    if alert is None or acc is None or not _may_see(alert, acc):
        raise AppError(status.HTTP_404_NOT_FOUND, "alert_not_found", "Alert not found.")
    return alert, acc


async def mark_read(user: User, alert_id: PydanticObjectId) -> None:
    alert, _ = await _get_visible(user, alert_id)
    if not _read(alert, user):
        await Alert.get_pymongo_collection().update_one(
            {"_id": alert.id, "read_by.user_id": {"$ne": user.id}},
            {"$push": {"read_by": AlertAck(user_id=user.id, at=utcnow()).model_dump()}},  # type: ignore[arg-type]
        )


async def mark_all_read(user: User) -> int:
    rows, _ = await _visible(user, STATUS_FILTERS["active"], None, 500)
    ids = [a.id for a in rows if not _read(a, user)]
    if ids:
        await Alert.get_pymongo_collection().update_many(
            {"_id": {"$in": ids}, "read_by.user_id": {"$ne": user.id}},
            {"$push": {"read_by": AlertAck(user_id=user.id, at=utcnow()).model_dump()}},  # type: ignore[arg-type]
        )
    return len(ids)


def _require_manager(acc: _Access) -> None:
    if not acc.manager:
        raise AppError(status.HTTP_403_FORBIDDEN, "forbidden", "Only the patient's caretaker can change an alert.")


async def _transition(user: User, alert_id: PydanticObjectId, to: AlertStatus, note: str | None) -> Alert:
    alert, acc = await _get_visible(user, alert_id)
    _require_manager(acc)
    if alert.status not in ACTIVE_STATUSES:
        raise AppError(status.HTTP_409_CONFLICT, "alert_closed", f"This alert is already {alert.status.value}.")
    if to == AlertStatus.ACKNOWLEDGED and alert.status == AlertStatus.ACKNOWLEDGED:
        raise AppError(status.HTTP_409_CONFLICT, "already_acknowledged", "This alert is already acknowledged.")
    if to == AlertStatus.DISMISSED and alert.type == AlertType.HELP_REQUEST:
        raise AppError(status.HTTP_409_CONFLICT, "cannot_dismiss",
                       "A request for help cannot be dismissed. Contact the patient, then mark it resolved with a note.")
    now = utcnow()
    before = alert.status.value
    upd: dict = {"status": to.value, "updated_at": now}
    if to == AlertStatus.ACKNOWLEDGED:
        upd |= {"acknowledged_at": now, "acknowledged_user": user.id}
    else:
        upd |= {"resolved_at": now, "resolved_by": user.id, "resolution_note": note, "active_key": None}
    res = await Alert.get_pymongo_collection().update_one(
        {"_id": alert.id, "status": before}, {"$set": upd,
                                               "$addToSet": {"read_by": AlertAck(user_id=user.id, at=now).model_dump()}})
    if res.modified_count == 0:
        raise AppError(status.HTTP_409_CONFLICT, "alert_changed", "Someone else changed this alert. Refresh and try again.")
    await audit.record(actor_id=user.id, action=f"alert.{to.value}", target_type="alert", target_id=alert.id,  # type: ignore[arg-type]
                       patient_id=alert.patient_id, before={"status": before},
                       after={"status": to.value, "type": alert.type.value, "note": note})
    if alert.flag_id and to in (AlertStatus.RESOLVED, AlertStatus.DISMISSED):
        flag = await WellbeingFlag.get(alert.flag_id)
        if flag is not None and flag.status == FlagStatus.OPEN:
            flag.status, flag.reviewed_by, flag.reviewed_at = FlagStatus.REVIEWED, user.id, now
            flag.review_note, flag.updated_at = note or f"Alert {to.value}", now
            await flag.save()
    return await Alert.get(alert.id)  # type: ignore[return-value]


async def acknowledge(user: User, alert_id: PydanticObjectId) -> None:
    await _transition(user, alert_id, AlertStatus.ACKNOWLEDGED, None)


async def resolve(user: User, alert_id: PydanticObjectId, data: AlertNote) -> None:
    await _transition(user, alert_id, AlertStatus.RESOLVED, data.note)


async def dismiss(user: User, alert_id: PydanticObjectId, data: AlertNote) -> None:
    await _transition(user, alert_id, AlertStatus.DISMISSED, data.note)
