"""Reminder devices: registration, pairing, revocation, config sync, heartbeat and events.

Pairing flow (spec "Pairing", hardened):
1. Device (first boot) POST /register -> 6-digit code (shown on the OLED, valid
   `device_pairing_minutes`, single use) + a claim secret only the device knows.
2. Caretaker enters the code in the app (POST /patients/{pid}/devices/pair).
3. Device polls POST /claim with its claim secret -> receives its token once.
   Until the device first uses the token, a lost claim response can be retried
   (a new token is issued; the old one stops working).

Event rules (Phase 3 dose records are reused; nothing is duplicated):
- A device can report triggered / acknowledged / snoozed / no_response. Never
  taken or skipped: a button press is not proof a medicine was swallowed.
- Every event is stored once in `device_events` (unique per device + event_id), so
  re-uploads are idempotent; original timestamps, device identity and the config
  version the device was running are kept.
- Statuses only move up (acknowledged > snoozed > triggered > scheduled). Final
  statuses (taken / skipped) and stronger statuses are never overwritten by stale
  or weaker device data; such events are still kept in the history ("recorded").
- A timely acknowledgement that arrives after the dose was marked missed corrects
  it to "acknowledged" (still not taken).
"""

import hashlib
import hmac
import logging
import re
import secrets
from datetime import date, datetime, timedelta

from beanie import PydanticObjectId
from beanie.operators import In
from fastapi import status
from pymongo.errors import DuplicateKeyError

from app.config import Settings, get_settings
from app.core.device_auth import DEVICE_TOKEN_PREFIX
from app.core.errors import AppError
from app.core.permissions import can_manage, require_patient_permission
from app.core.security import hash_token
from app.core.time import utcnow
from app.models.device import Device, DeviceEvent, DeviceEventOutcome, DeviceStatus, Heartbeat
from app.models.dose import AdherenceEvent, DoseRecord, DoseStatus, EventSource, EventType, ReportKind
from app.models.medication import Medication, MedicationStatus
from app.models.patient import Patient
from app.models.patient_membership import MembershipStatus, PatientMembership, Permission
from app.models.schedule import Schedule, ScheduleStatus
from app.models.user import User
from app.schemas.devices import (
    ClaimRequest,
    ClaimResponse,
    ConfigSchedule,
    DeviceConfig,
    DeviceDoseOut,
    DeviceEventIn,
    DeviceEventType,
    DeviceOut,
    DeviceStatusOut,
    EventBatch,
    EventBatchResult,
    HeartbeatIn,
    HeartbeatOut,
    HeartbeatResult,
    PairRequest,
    RegisterRequest,
    RegisterResponse,
    RejectedEvent,
    ReminderSettings,
    RevokeRequest,
)
from app.services import audit, dose_service
from app.services.login_throttle import LoginThrottle

logger = logging.getLogger(__name__)

REPEAT_EVERY_MIN = 5  # spec: device repeats the voice every 5 minutes...
MAX_REPEATS = 3  # ...up to 3 times, then records no_response
FUTURE_TOLERANCE = timedelta(minutes=5)  # device clock may be slightly ahead
EVENT_ID_RE = re.compile(r"^[A-Za-z0-9_\-.:]{4,64}$")
DOSE_KEY_RE = re.compile(r"^([0-9a-f]{24})\|(\d{4}-\d{2}-\d{2})\|(([01]\d|2[0-3]):[0-5]\d)$")
DOSE_RANK = {DoseStatus.SCHEDULED: 0, DoseStatus.TRIGGERED: 1, DoseStatus.SNOOZED: 2, DoseStatus.ACKNOWLEDGED: 3}
TARGET = {
    DeviceEventType.TRIGGERED: DoseStatus.TRIGGERED,
    DeviceEventType.SNOOZED: DoseStatus.SNOOZED,
    DeviceEventType.ACKNOWLEDGED: DoseStatus.ACKNOWLEDGED,
}


def _err(code: int, error: str, message: str, headers: dict | None = None) -> AppError:
    return AppError(code, error, message, headers)


def _code_hash(code: str, settings: Settings) -> str:
    return hmac.new(settings.jwt_secret.encode(), f"pair:{code}".encode(), hashlib.sha256).hexdigest()


def _first_name(p: Patient) -> str:
    return p.preferred_name or p.full_name.split()[0]


def _is_online(d: Device, settings: Settings, now: datetime) -> bool:
    return d.last_seen_at is not None and now - d.last_seen_at <= timedelta(minutes=settings.device_offline_minutes)


# ================================================================ device side: pairing


async def register(data: RegisterRequest, throttle: LoginThrottle, settings: Settings | None = None) -> RegisterResponse:
    settings = settings or get_settings()
    key = f"register:{data.device_uid}"
    wait = throttle.retry_after(key)
    if wait:
        raise _err(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_requests",
                   "Too many registration attempts. Try again later.", {"Retry-After": str(wait)})
    throttle.record_failure(key)  # counts every registration (limit per window)

    now = utcnow()
    device = await Device.find_one(Device.device_uid == data.device_uid)
    if device is not None and device.status == DeviceStatus.PAIRED:
        raise _err(status.HTTP_409_CONFLICT, "device_already_paired",
                   "This device is already paired. Revoke it in the app before pairing it again.")

    # Free codes of registrations that expired, so a new code can never collide with them.
    await Device.get_pymongo_collection().update_many(
        {"pairing_code_hash": {"$type": "string"}, "pairing_expires_at": {"$lt": now}},
        {"$set": {"pairing_code_hash": None}},
    )
    claim_secret = secrets.token_urlsafe(32)
    expires = now + timedelta(minutes=settings.device_pairing_minutes)
    for _ in range(10):
        code = f"{secrets.randbelow(1_000_000):06d}"
        fields = {
            "status": DeviceStatus.UNPAIRED.value, "patient_id": None, "label": None,
            "firmware_version": data.firmware_version,
            "claim_secret_hash": hash_token(claim_secret),
            "pairing_code_hash": _code_hash(code, settings), "pairing_expires_at": expires,
            "token_hash": None, "token_issued_at": None, "token_used_at": None,
            "registered_at": now, "updated_at": now,
        }
        try:
            if device is None:
                device = Device(device_uid=data.device_uid, **{k: v for k, v in fields.items() if k != "status"})
                await device.insert()
            else:
                await Device.get_pymongo_collection().update_one({"_id": device.id}, {"$set": fields})
            break
        except DuplicateKeyError as exc:
            if "device_uid" in str(exc):  # two first-boot registrations raced
                raise _err(status.HTTP_409_CONFLICT, "registration_conflict", "Please try again.") from exc
            device = await Device.find_one(Device.device_uid == data.device_uid)  # code collision: retry
    else:  # pragma: no cover - 10 collisions in a row is practically impossible
        raise _err(status.HTTP_503_SERVICE_UNAVAILABLE, "try_again", "Please try again.")

    logger.info("Device registered uid=%s (awaiting pairing)", data.device_uid)
    return RegisterResponse(pairing_code=code, expires_at=expires, claim_secret=claim_secret)


async def claim(data: ClaimRequest) -> tuple[int, ClaimResponse]:
    device = await Device.find_one(Device.device_uid == data.device_uid)
    if (
        device is None or device.claim_secret_hash is None
        or not hmac.compare_digest(device.claim_secret_hash, hash_token(data.claim_secret))
    ):
        raise _err(status.HTTP_401_UNAUTHORIZED, "invalid_claim", "Unknown device or claim secret. Register again.")

    now = utcnow()
    if device.status == DeviceStatus.UNPAIRED:
        if device.pairing_expires_at is None or device.pairing_expires_at < now:
            raise _err(status.HTTP_410_GONE, "pairing_expired", "The pairing code expired. Register again for a new code.")
        return status.HTTP_202_ACCEPTED, ClaimResponse(status="waiting")

    if device.status != DeviceStatus.PAIRED or device.token_used_at is not None:
        raise _err(status.HTTP_401_UNAUTHORIZED, "invalid_claim", "Unknown device or claim secret. Register again.")

    token = DEVICE_TOKEN_PREFIX + secrets.token_urlsafe(40)
    await Device.get_pymongo_collection().update_one(
        {"_id": device.id, "status": DeviceStatus.PAIRED.value},
        {"$set": {"token_hash": hash_token(token), "token_issued_at": now, "updated_at": now}},
    )
    patient = await Patient.get(device.patient_id)
    logger.info("Device token issued device=%s", device.id)
    return status.HTTP_200_OK, ClaimResponse(
        status="paired", device_id=str(device.id), device_token=token,
        patient_first_name=_first_name(patient) if patient else None,
    )


# ================================================================ caretaker side


async def _device_outs(devices: list[Device], settings: Settings) -> list[DeviceOut]:
    now = utcnow()
    patients = {p.id: p for p in await Patient.find(In(Patient.id, [d.patient_id for d in devices if d.patient_id])).to_list()}
    out = []
    for d in devices:
        p = patients.get(d.patient_id) if d.patient_id else None
        online = d.status == DeviceStatus.PAIRED and _is_online(d, settings, now)
        if d.status == DeviceStatus.REVOKED:
            connection, sync = "revoked", "revoked"
        elif d.last_seen_at is None:
            connection, sync = "never_connected", "unknown"
        else:
            connection = "online" if online else "offline"
            if p is not None and d.applied_config_version != p.config_version:
                sync = "pending_on_device"
            elif d.last_heartbeat is not None and d.last_heartbeat.queue_len > 0:
                sync = "events_waiting"
            elif d.last_heartbeat is None:
                sync = "unknown"
            else:
                sync = "up_to_date"
        hb = d.last_heartbeat
        out.append(DeviceOut(
            id=str(d.id), device_uid=d.device_uid, label=d.label, status=d.status.value,
            patient_id=str(d.patient_id) if d.patient_id else None, patient_name=p.full_name if p else None,
            firmware_version=d.firmware_version, online=online, connection=connection,
            last_seen_at=d.last_seen_at,
            last_heartbeat=HeartbeatOut(at=hb.at, battery_pct=hb.battery_pct, wifi_rssi=hb.wifi_rssi,
                                        storage_free_kb=hb.storage_free_kb, queue_len=hb.queue_len, time_valid=hb.time_valid)
            if hb else None,
            applied_config_version=d.applied_config_version,
            latest_config_version=p.config_version if p else None,
            config_in_sync=(d.applied_config_version == p.config_version) if p and d.applied_config_version is not None else None,
            sync_status=sync, last_event_at=d.last_event_at, paired_at=d.paired_at,
            revoked_at=d.revoked_at, revoke_reason=d.revoke_reason,
        ))
    return out


async def list_my_devices(user: User, settings: Settings | None = None) -> list[DeviceOut]:
    """Devices of every patient this user manages (paired and previously revoked)."""
    settings = settings or get_settings()
    memberships = await PatientMembership.find(
        PatientMembership.user_id == user.id, PatientMembership.status == MembershipStatus.ACTIVE
    ).to_list()
    pids = [m.patient_id for m in memberships if can_manage(user, m)]
    if not pids:
        return []
    devices = await Device.find(In(Device.patient_id, pids), In(Device.status, ["paired", "revoked"])).sort(
        "-paired_at"
    ).to_list()
    return await _device_outs(devices, settings)


async def list_patient_devices(user: User, patient_id: PydanticObjectId, settings: Settings | None = None) -> list[DeviceOut]:
    settings = settings or get_settings()
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    devices = await Device.find(Device.patient_id == patient_id, In(Device.status, ["paired", "revoked"])).sort(
        "-paired_at"
    ).to_list()
    return await _device_outs(devices, settings)


async def pair(
    user: User, patient_id: PydanticObjectId, data: PairRequest, throttle: LoginThrottle,
    settings: Settings | None = None,
) -> DeviceOut:
    settings = settings or get_settings()
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    key = f"pair:{user.id}"
    wait = throttle.retry_after(key)
    if wait:
        raise _err(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts",
                   f"Too many wrong codes. Try again in {max(1, wait // 60)} minute(s).", {"Retry-After": str(wait)})

    if await Device.find_one(Device.patient_id == patient_id, Device.status == DeviceStatus.PAIRED):
        raise _err(status.HTTP_409_CONFLICT, "patient_has_device",
                   "This patient already has a paired device. Revoke it first to pair a different one.")

    now = utcnow()
    code_hash = _code_hash(data.pairing_code, settings)
    try:
        res = await Device.get_pymongo_collection().update_one(
            {"pairing_code_hash": code_hash, "status": DeviceStatus.UNPAIRED.value, "pairing_expires_at": {"$gt": now}},
            {"$set": {
                "status": DeviceStatus.PAIRED.value, "patient_id": patient_id, "label": data.label,
                "paired_by": user.id, "paired_at": now, "pairing_code_hash": None, "pairing_expires_at": None,
                "revoked_at": None, "revoked_by": None, "revoke_reason": None,
                "last_seen_at": None, "last_heartbeat": None, "applied_config_version": None,
                "queue_empty_at": None, "last_event_at": None, "last_config_at": None, "updated_at": now,
            }},
        )
    except DuplicateKeyError as exc:  # another device was paired to this patient at the same moment
        raise _err(status.HTTP_409_CONFLICT, "patient_has_device",
                   "This patient already has a paired device. Revoke it first to pair a different one.") from exc
    if res.modified_count != 1:
        throttle.record_failure(key)
        raise _err(status.HTTP_400_BAD_REQUEST, "invalid_pairing_code",
                   "This code is not valid or has expired. Check the code on the device screen.")
    throttle.reset(key)
    device = await Device.find_one(Device.patient_id == patient_id, Device.status == DeviceStatus.PAIRED)
    await audit.record(actor_id=user.id, action="device.paired", target_type="device",  # type: ignore[arg-type]
                       target_id=device.id, patient_id=patient_id,  # type: ignore[union-attr]
                       after={"device_uid": device.device_uid, "label": data.label})  # type: ignore[union-attr]
    from app.services import firebase_bridge  # local import: the bridge depends on this module

    await firebase_bridge.on_paired(device)  # type: ignore[arg-type]
    return (await _device_outs([device], settings))[0]  # type: ignore[list-item]


async def revoke(
    user: User, patient_id: PydanticObjectId, device_id: PydanticObjectId, data: RevokeRequest,
    settings: Settings | None = None,
) -> DeviceOut:
    settings = settings or get_settings()
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    device = await Device.get(device_id)
    if device is None or device.patient_id != patient_id:
        raise _err(status.HTTP_404_NOT_FOUND, "device_not_found", "Device not found.")
    if device.status != DeviceStatus.PAIRED:
        raise _err(status.HTTP_409_CONFLICT, "device_not_paired", "This device is not paired.")
    now = utcnow()
    res = await Device.get_pymongo_collection().update_one(
        {"_id": device.id, "status": DeviceStatus.PAIRED.value},
        {"$set": {"status": DeviceStatus.REVOKED.value, "token_hash": None, "claim_secret_hash": None,
                  "revoked_at": now, "revoked_by": user.id, "revoke_reason": data.reason, "updated_at": now}},
    )
    if res.modified_count != 1:
        raise _err(status.HTTP_409_CONFLICT, "device_not_paired", "This device is not paired.")
    await audit.record(actor_id=user.id, action="device.revoked", target_type="device",  # type: ignore[arg-type]
                       target_id=device.id, patient_id=patient_id,  # type: ignore[arg-type]
                       before={"status": "paired"}, after={"status": "revoked", "reason": data.reason})
    from app.services import firebase_bridge

    await firebase_bridge.on_revoked(device)  # closes Firebase access too (retried until it succeeds)
    return (await _device_outs([await Device.get(device.id)], settings))[0]  # type: ignore[list-item]


async def send_command(
    user: User, patient_id: PydanticObjectId, device_id: PydanticObjectId, ctype: str
) -> tuple[str, datetime]:
    from app.services import firebase_bridge
    from app.services.realtime import RealtimeError, get_store

    await require_patient_permission(user, patient_id, Permission.MANAGE)
    device = await Device.get(device_id)
    if device is None or device.patient_id != patient_id or device.status != DeviceStatus.PAIRED:
        raise _err(status.HTTP_404_NOT_FOUND, "device_not_found", "Device not found.")
    store = get_store()
    if store is None:
        raise _err(status.HTTP_409_CONFLICT, "realtime_not_enabled",
                   "Real-time commands need Firebase to be configured on the server.")
    try:
        return await firebase_bridge.send_command(store, device, ctype)
    except RealtimeError as exc:
        raise _err(status.HTTP_503_SERVICE_UNAVAILABLE, "realtime_unavailable",
                   "Could not reach the real-time service. Please try again.") from exc


# ================================================================ device side: sync


async def _patient_of(device: Device) -> Patient:
    patient = await Patient.get(device.patient_id)
    if patient is None:  # pragma: no cover - patients are never deleted
        raise _err(status.HTTP_401_UNAUTHORIZED, "invalid_device_token", "Device is not paired.")
    return patient


async def build_config(device: Device) -> DeviceConfig:
    patient = await _patient_of(device)
    schedules = await Schedule.find(
        Schedule.patient_id == patient.id, Schedule.status == ScheduleStatus.ACTIVE
    ).sort("+created_at").to_list()
    meds = {m.id: m for m in await Medication.find(
        In(Medication.id, [s.medication_id for s in schedules]), Medication.status == MedicationStatus.ACTIVE
    ).to_list()}
    await Device.get_pymongo_collection().update_one({"_id": device.id}, {"$set": {"last_config_at": utcnow()}})
    from app.services import voice_service  # Phase 5 (local import: voice_service imports medication_service)

    clips, default_clip = await voice_service.device_clips(patient.id)  # type: ignore[arg-type]
    live = [s for s in schedules if s.medication_id in meds]
    needed = {s.voice_recording_id for s in live if s.voice_recording_id in clips}
    if default_clip is not None:
        needed.add(default_clip.id)
    return DeviceConfig(
        config_version=patient.config_version, server_time=utcnow(),
        patient_first_name=_first_name(patient), timezone=patient.timezone, language=patient.language,
        reminder=ReminderSettings(snooze_minutes=dose_service.SNOOZE_MINUTES, max_snoozes=dose_service.MAX_SNOOZES,
                                  repeat_every_min=REPEAT_EVERY_MIN, max_repeats=MAX_REPEATS),
        schedules=[
            ConfigSchedule(
                schedule_id=str(s.id), medication_id=str(s.medication_id), medication_name=meds[s.medication_id].name,
                medication_strength=meds[s.medication_id].strength, dose_text=meds[s.medication_id].dose_text(),
                instructions=meds[s.medication_id].instructions, times=s.times, days_of_week=s.days_of_week,
                start_date=s.start_date,
                end_date=min([d for d in (s.end_date, meds[s.medication_id].end_date) if d], default=None),
                grace_minutes=s.grace_minutes,
                voice_recording_id=str(s.voice_recording_id) if s.voice_recording_id in clips else None,
            )
            for s in live
        ],
        audio_manifest=[voice_service.manifest_entry(clips[i]) for i in sorted(needed, key=str)],
        default_recording_id=str(default_clip.id) if default_clip else None,
    )


async def latest_config_version(device: Device) -> int:
    return (await _patient_of(device)).config_version


async def heartbeat(device: Device, data: HeartbeatIn, seen_at: datetime | None = None) -> HeartbeatResult:
    """`seen_at`: when the device reported (Firebase status uses the server timestamp
    of its write); defaults to now (HTTPS heartbeat)."""
    now = utcnow()
    seen = seen_at or now
    patient = await _patient_of(device)
    hb = Heartbeat(at=seen, **data.model_dump())
    update: dict = {"last_heartbeat": hb.model_dump(), "updated_at": now}
    if seen_at is not None:
        update["last_seen_at"] = seen
    if data.config_version is not None:
        update["applied_config_version"] = data.config_version
    if data.firmware_version:
        update["firmware_version"] = data.firmware_version
    if data.queue_len == 0:
        update["queue_empty_at"] = seen
    await Device.get_pymongo_collection().update_one({"_id": device.id, "status": "paired"}, {"$set": update})
    if data.queue_len == 0:
        # The device has delivered everything: doses past their grace window can be decided now.
        await dose_service.mark_missed(now, patient.id)  # type: ignore[arg-type]
    return HeartbeatResult(server_time=now, latest_config_version=patient.config_version,
                           config_changed=data.config_version != patient.config_version)


async def upcoming(device: Device, hours: int = 24) -> list[DeviceDoseOut]:
    now = utcnow()
    await dose_service.refresh_patient(device.patient_id, now)  # type: ignore[arg-type]
    doses = await DoseRecord.find(
        DoseRecord.patient_id == device.patient_id,
        DoseRecord.scheduled_at >= now - timedelta(hours=2),
        DoseRecord.scheduled_at <= now + timedelta(hours=hours),
    ).sort("+scheduled_at").limit(50).to_list()
    return [DeviceDoseOut(dose_id=str(d.id), dose_key=d.dose_key, schedule_id=str(d.schedule_id),
                          medication_id=str(d.medication_id), local_date=d.local_date, local_time=d.local_time,
                          scheduled_at=d.scheduled_at, medication_name=d.medication_name, dose_text=d.dose_text,
                          instructions=d.instructions, status=d.status.value) for d in doses]


async def device_status(device: Device) -> DeviceStatusOut:
    patient = await _patient_of(device)
    fresh = await Device.get(device.id)
    return DeviceStatusOut(
        device_id=str(device.id), status=fresh.status.value, patient_first_name=_first_name(patient),  # type: ignore[union-attr]
        server_time=utcnow(), latest_config_version=patient.config_version,
        applied_config_version=fresh.applied_config_version,  # type: ignore[union-attr]
        config_in_sync=(fresh.applied_config_version == patient.config_version)  # type: ignore[union-attr]
        if fresh.applied_config_version is not None else None,  # type: ignore[union-attr]
        last_seen_at=fresh.last_seen_at,  # type: ignore[union-attr]
        queue_len_reported=fresh.last_heartbeat.queue_len if fresh.last_heartbeat else None,  # type: ignore[union-attr]
        last_event_at=fresh.last_event_at,  # type: ignore[union-attr]
    )


# ================================================================ device side: events


async def _apply(dose: DoseRecord, etype: DeviceEventType, occurred_at: datetime, now: datetime
                 ) -> tuple[DeviceEventOutcome, str | None, DoseStatus, DoseStatus]:
    """Apply one device event to its dose. Returns (outcome, detail, before, after)."""
    for _ in range(3):  # retry if the dose changed concurrently
        before = dose.status
        if etype == DeviceEventType.NO_RESPONSE:
            return DeviceEventOutcome.RECORDED, "No response on the device; the missed-dose rule decides", before, before
        target = TARGET[etype]
        if before in (DoseStatus.TAKEN, DoseStatus.SKIPPED):
            return DeviceEventOutcome.RECORDED, f"Dose already {before.value}; not changed", before, before
        if before == DoseStatus.MISSED:
            if etype == DeviceEventType.ACKNOWLEDGED and occurred_at <= dose.missed_after:
                pass  # timely acknowledgement that arrived late: correct the false "missed"
            else:
                return DeviceEventOutcome.RECORDED, "Dose already missed; event kept in history", before, before
        elif DOSE_RANK[target] < DOSE_RANK[before] or (DOSE_RANK[target] == DOSE_RANK[before] and target != DoseStatus.SNOOZED):
            return DeviceEventOutcome.RECORDED, f"Dose already {before.value}; older or weaker event not applied", before, before

        update: dict = {"status": target.value, "status_at": now}
        if target == DoseStatus.SNOOZED:
            update["snooze_count"] = dose.snooze_count + 1
            update["snoozed_until"] = occurred_at + timedelta(minutes=dose_service.SNOOZE_MINUTES)
        if before == DoseStatus.MISSED:
            update["resolved_at"] = None
        res = await DoseRecord.get_pymongo_collection().update_one(
            {"_id": dose.id, "status": before.value, "snooze_count": dose.snooze_count}, {"$set": update}
        )
        if res.modified_count == 1:
            detail = "Corrected from missed: the acknowledgement was made in time but arrived late" \
                if before == DoseStatus.MISSED else None
            return DeviceEventOutcome.APPLIED, detail, before, target
        dose = await DoseRecord.get(dose.id)  # type: ignore[assignment]
    return DeviceEventOutcome.RECORDED, "Dose was changed at the same moment; event kept in history", dose.status, dose.status


async def receive_events(device: Device, batch: EventBatch, transport: str = "https") -> EventBatchResult:
    """Process a batch from either transport (HTTPS POST /events or the Firebase
    bridge). Idempotent across both: an event id is processed once per device."""
    now = utcnow()
    patient_id = device.patient_id
    await dose_service.refresh_patient(patient_id, now)  # type: ignore[arg-type]  # dose records are up to date
    accepted: list[str] = []
    duplicates: list[str] = []
    rejected: list[RejectedEvent] = []
    seen: set[str] = set()
    sched_cache: dict[str, Schedule | None] = {}

    for ev in batch.events:
        eid = ev.event_id
        if not EVENT_ID_RE.match(eid or ""):
            rejected.append(RejectedEvent(event_id=str(eid)[:64], reason="invalid_event_id"))
            continue
        if eid in seen or await DeviceEvent.find_one(DeviceEvent.device_id == device.id, DeviceEvent.event_id == eid):
            duplicates.append(eid)
            continue
        seen.add(eid)

        reason = None
        if not ev.dose_key and ev.dose_id:
            try:
                ref = await DoseRecord.get(PydanticObjectId(ev.dose_id))
            except Exception:  # noqa: BLE001 - malformed id
                ref = None
            if ref is None or ref.patient_id != patient_id:
                rejected.append(RejectedEvent(event_id=eid, reason="dose_not_for_this_patient"))
                continue
            ev.dose_key = ref.dose_key
        if ev.type in ("taken", "skipped"):
            reason = "device_cannot_report_taken_or_skipped"
        elif ev.type not in {t.value for t in DeviceEventType}:
            reason = "unknown_event_type"
        elif ev.occurred_at.tzinfo is None:
            reason = "timestamp_needs_timezone"
        elif ev.occurred_at > now + FUTURE_TOLERANCE:
            reason = "occurred_in_future"
        elif ev.time_source not in (None, "ntp", "rtc"):
            reason = "invalid_time_source"
        m = DOSE_KEY_RE.match(ev.dose_key or "")
        if reason is None and m is None:
            reason = "invalid_dose_key"
        if reason is None:
            sid = m.group(1)  # type: ignore[union-attr]
            if sid not in sched_cache:
                sched_cache[sid] = await Schedule.get(PydanticObjectId(sid))
            sch = sched_cache[sid]
            if sch is None or sch.patient_id != patient_id:
                reason = "dose_not_for_this_patient"  # same answer whether it exists or not
        if reason is None:
            try:
                date.fromisoformat(m.group(2))  # type: ignore[union-attr]
            except ValueError:
                reason = "invalid_dose_key"
        if reason:
            rejected.append(RejectedEvent(event_id=eid, reason=reason))
            continue

        etype = DeviceEventType(ev.type)
        dose = await DoseRecord.find_one(DoseRecord.dose_key == ev.dose_key)
        if dose is not None and ev.occurred_at < dose.scheduled_at - dose_service.EARLY_WINDOW:
            rejected.append(RejectedEvent(event_id=eid, reason="before_dose_time"))
            continue

        # Claim the event id first: a concurrent re-upload of the same event becomes a duplicate.
        record = DeviceEvent(
            device_id=device.id, patient_id=patient_id, event_id=eid, dose_key=ev.dose_key,  # type: ignore[arg-type]
            type=etype.value, occurred_at=ev.occurred_at, received_at=now, config_version=ev.config_version,
            time_source=ev.time_source, outcome=DeviceEventOutcome.UNMATCHED, transport=transport,
            detail="No planned dose with this key (for example, the schedule changed before the device synced)",
        )
        try:
            await record.insert()
        except DuplicateKeyError:
            duplicates.append(eid)
            continue
        accepted.append(eid)
        if dose is None:
            continue

        outcome, detail, before, after = await _apply(dose, etype, ev.occurred_at, now)
        await DeviceEvent.get_pymongo_collection().update_one(
            {"_id": record.id},
            {"$set": {"outcome": outcome.value, "detail": detail, "dose_id": dose.id,
                      "status_before": before.value, "status_after": after.value}},
        )
        try:
            await AdherenceEvent(
                event_id=f"device-{device.id}-{eid}", dose_id=dose.id, dose_key=dose.dose_key,  # type: ignore[arg-type]
                patient_id=patient_id, type=EventType(etype.value), status_before=before, status_after=after,  # type: ignore[arg-type]
                occurred_at=ev.occurred_at, received_at=now, source=EventSource.DEVICE, report_kind=ReportKind.DEVICE,
                actor_role="device", note=detail, device_id=device.id, config_version=ev.config_version,
                time_source=ev.time_source or "rtc",
            ).insert()
        except DuplicateKeyError:
            pass

    if accepted:
        await Device.get_pymongo_collection().update_one({"_id": device.id}, {"$set": {"last_event_at": now}})
    logger.info("Device %s sent %d event(s) via %s: %d accepted, %d duplicate, %d rejected",
                device.id, len(batch.events), transport, len(accepted), len(duplicates), len(rejected))
    return EventBatchResult(accepted=accepted, duplicates=duplicates, rejected=rejected, server_time=now)
