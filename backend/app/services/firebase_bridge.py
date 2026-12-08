"""Bridge between MongoDB (source of truth) and Firebase Realtime Database
(real-time device transport). See docs/HARDWARE_INTEGRATION_GUIDE.md for the paths.

    registry/{device_id}                   backend only   {active, config_version, updated_at}
    devices/{device_id}/config             backend -> dev  schedules + reminder settings (minimal data)
    devices/{device_id}/doses/{dose_id}    backend -> dev  planned doses for the next 48 h + status
    devices/{device_id}/commands/{cmd_id}  backend -> dev  {type, created_at, ...}
    devices/{device_id}/command_acks/{id}  dev -> backend  {done_at}
    devices/{device_id}/status             dev -> backend  heartbeat fields + last_seen (server time)
    devices/{device_id}/events/{event_id}  dev -> backend  one event, create-only
    devices/{device_id}/event_acks/{id}    backend -> dev  {result, reason, received_at}

Security rules (firebase/database.rules.json) let a device's Firebase user
`device_<device_id>` touch only its own subtree, only while registry/<id>/active
is true. Only the backend (Admin SDK) can write registry, config, doses,
commands and acks.

Every operation is idempotent; the sync job repeats until Firebase confirms, so a
temporary Firebase outage never loses events or leaves a revoked device active.
"""

import hashlib
import json
import logging
import secrets
from datetime import datetime, timedelta

from beanie.operators import In

from app.config import Settings, get_settings
from app.core.time import utcnow
from app.models.device import Device, DeviceStatus
from app.models.dose import UNANSWERED, DoseRecord
from app.models.patient import Patient
from app.schemas.devices import DeviceEventIn, EventBatch, HeartbeatIn, MAX_EVENTS_PER_BATCH
from app.services import device_service
from app.services.realtime import RealtimeError, RealtimeStore, get_store

logger = logging.getLogger(__name__)

DOSES_AHEAD = timedelta(hours=48)
ACK_RETENTION = timedelta(hours=24)


def device_uid(device_id: object) -> str:
    """Firebase Auth uid of a device (rules compare auth.uid with this)."""
    return f"device_{device_id}"


def _ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def _from_ms(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=utcnow().tzinfo)


# ---------------------------------------------------------------- backend -> device


async def publish_config(store: RealtimeStore, device: Device) -> int:
    cfg = await device_service.build_config(device)
    payload = cfg.model_dump(mode="json")
    payload["device_id"] = str(device.id)
    await store.set(f"devices/{device.id}/config", payload)
    await store.update(f"registry/{device.id}", {"active": True, "config_version": cfg.config_version,
                                                 "updated_at": _ms(utcnow())})
    await Device.get_pymongo_collection().update_one(
        {"_id": device.id}, {"$set": {"firebase_config_version": cfg.config_version}})
    return cfg.config_version


async def publish_doses(store: RealtimeStore, device: Device, now: datetime) -> bool:
    doses = await DoseRecord.find(
        DoseRecord.patient_id == device.patient_id,
        DoseRecord.scheduled_at >= now - timedelta(hours=2),
        DoseRecord.scheduled_at <= now + DOSES_AHEAD,
    ).sort("+scheduled_at").limit(100).to_list()
    payload = {
        str(d.id): {
            "dose_id": str(d.id), "dose_key": d.dose_key, "schedule_id": str(d.schedule_id),
            "medication_id": str(d.medication_id), "medication_name": d.medication_name,
            "dose_text": d.dose_text, "local_date": d.local_date.isoformat(), "local_time": d.local_time,
            "scheduled_at": d.scheduled_at.isoformat(), "status": d.status.value,
            # Device may skip ringing for a dose already answered in the app.
            "answered": d.status not in UNANSWERED,
        }
        for d in doses
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    if digest == device.firebase_doses_hash:
        return False
    await store.set(f"devices/{device.id}/doses", payload or None)
    await Device.get_pymongo_collection().update_one({"_id": device.id}, {"$set": {"firebase_doses_hash": digest}})
    device.firebase_doses_hash = digest
    return True


async def send_command(store: RealtimeStore, device: Device, ctype: str, extra: dict | None = None) -> tuple[str, datetime]:
    now = utcnow()
    cmd_id = f"cmd-{_ms(now)}-{secrets.token_hex(4)}"
    await store.set(f"devices/{device.id}/commands/{cmd_id}", {"type": ctype, "created_at": _ms(now), **(extra or {})})
    return cmd_id, now


async def activate(store: RealtimeStore, device: Device) -> None:
    """After pairing: open the device's Firebase subtree and publish its config."""
    version = await publish_config(store, device)
    await publish_doses(store, device, utcnow())
    await send_command(store, device, "config_updated", {"config_version": version})


async def deactivate(store: RealtimeStore, device: Device) -> None:
    """After revocation: close access first (rules check registry), then clean up."""
    await store.set(f"registry/{device.id}", {"active": False, "updated_at": _ms(utcnow())})
    await store.revoke_user_sessions(device_uid(device.id))
    await store.delete(f"devices/{device.id}")
    await Device.get_pymongo_collection().update_one({"_id": device.id}, {"$set": {"firebase_cleanup_pending": False}})


# ---------------------------------------------------------------- device -> backend


async def ingest_events(store: RealtimeStore, device: Device) -> int:
    raw = await store.get(f"devices/{device.id}/events")
    if not isinstance(raw, dict) or not raw:
        return 0
    now = utcnow()
    good: list[DeviceEventIn] = []
    acks: dict[str, dict] = {}
    for key, value in raw.items():
        try:
            ev = DeviceEventIn.model_validate(value)
            if ev.event_id != key:
                raise ValueError("event_id must equal its key")
            good.append(ev)
        except Exception:  # noqa: BLE001 - malformed event written by a device
            acks[key] = {"result": "rejected", "reason": "malformed_event", "received_at": _ms(now)}

    for i in range(0, len(good), MAX_EVENTS_PER_BATCH):
        res = await device_service.receive_events(
            device, EventBatch(events=good[i:i + MAX_EVENTS_PER_BATCH]), transport="firebase")
        stamp = _ms(res.server_time)
        for eid in res.accepted:
            acks[eid] = {"result": "accepted", "received_at": stamp}
        for eid in res.duplicates:
            acks.setdefault(eid, {"result": "duplicate", "received_at": stamp})
        for r in res.rejected:
            acks[r.event_id] = {"result": "rejected", "reason": r.reason, "received_at": stamp}

    # Ack first, then remove the processed events. If the delete fails the next run
    # sees them again and reports them as duplicates: nothing is lost or doubled.
    await store.update(f"devices/{device.id}/event_acks", acks)
    await store.update(f"devices/{device.id}/events", {k: None for k in raw})
    return len(raw)


async def ingest_status(store: RealtimeStore, device: Device) -> bool:
    status = await store.get(f"devices/{device.id}/status")
    if not isinstance(status, dict):
        return False
    seen_ms = status.get("last_seen")
    if not isinstance(seen_ms, (int, float)) or (device.firebase_status_seen_ms or 0) >= seen_ms:
        return False
    fields = {k: status[k] for k in HeartbeatIn.model_fields if k in status}
    try:
        hb = HeartbeatIn.model_validate(fields)
    except Exception:  # noqa: BLE001
        logger.warning("Ignoring invalid Firebase status from device %s", device.id)
        return False
    seen = min(_from_ms(int(seen_ms)), utcnow())
    await device_service.heartbeat(device, hb, seen_at=seen)
    await Device.get_pymongo_collection().update_one(
        {"_id": device.id}, {"$set": {"firebase_status_seen_ms": int(seen_ms)}})
    device.firebase_status_seen_ms = int(seen_ms)
    return True


async def ingest_command_acks(store: RealtimeStore, device: Device) -> int:
    acks = await store.get(f"devices/{device.id}/command_acks")
    if not isinstance(acks, dict) or not acks:
        return 0
    await store.update(f"devices/{device.id}/commands", {k: None for k in acks})
    await store.update(f"devices/{device.id}/command_acks", {k: None for k in acks})
    return len(acks)


async def prune_event_acks(store: RealtimeStore, device: Device, now: datetime) -> None:
    acks = await store.get(f"devices/{device.id}/event_acks")
    if not isinstance(acks, dict):
        return
    cutoff = _ms(now - ACK_RETENTION)
    old = {k: None for k, v in acks.items() if isinstance(v, dict) and v.get("received_at", 0) < cutoff}
    if old:
        await store.update(f"devices/{device.id}/event_acks", old)


# ---------------------------------------------------------------- the sync job


async def sync_device(store: RealtimeStore, device: Device, patient: Patient, now: datetime) -> None:
    if device.firebase_config_version != patient.config_version:
        version = await publish_config(store, device)
        await send_command(store, device, "config_updated", {"config_version": version})
    # Events before status: a status that reports an empty queue then means
    # everything up to that moment has been processed (missed-dose rule).
    await ingest_events(store, device)
    await ingest_status(store, device)
    await ingest_command_acks(store, device)
    await publish_doses(store, device, now)
    await prune_event_acks(store, device, now)


async def sync_all(store: RealtimeStore | None = None, now: datetime | None = None) -> None:
    store = store or get_store()
    if store is None:
        return
    now = now or utcnow()
    for device in await Device.find(Device.firebase_cleanup_pending == True).to_list():  # noqa: E712
        try:
            await deactivate(store, device)
        except RealtimeError:
            logger.warning("Firebase cleanup for revoked device %s still pending", device.id)
    devices = await Device.find(Device.status == DeviceStatus.PAIRED).to_list()
    patients = {p.id: p for p in await Patient.find(In(Patient.id, [d.patient_id for d in devices])).to_list()}
    for device in devices:
        patient = patients.get(device.patient_id)  # type: ignore[arg-type]
        if patient is None:
            continue
        try:
            await sync_device(store, device, patient, now)
        except RealtimeError as exc:
            logger.warning("Firebase sync failed for device %s: %s", device.id, exc)
        except Exception:  # noqa: BLE001 - one device must not stop the others
            logger.exception("Firebase sync error for device %s", device.id)


# ---------------------------------------------------------------- hooks used by device_service


async def on_paired(device: Device) -> None:
    store = get_store()
    if store is None:
        return
    try:
        await activate(store, device)
    except RealtimeError as exc:  # the sync job publishes it later (config version mismatch)
        logger.warning("Firebase activation for device %s deferred: %s", device.id, exc)


async def on_revoked(device: Device) -> None:
    store = get_store()
    if store is None:
        return
    await Device.get_pymongo_collection().update_one({"_id": device.id}, {"$set": {"firebase_cleanup_pending": True}})
    try:
        await deactivate(store, device)
    except RealtimeError as exc:  # retried by the sync job until it succeeds
        logger.warning("Firebase revocation for device %s pending: %s", device.id, exc)


async def custom_token_for(device: Device, settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    store = get_store(settings)
    if store is None:
        raise RealtimeError("not_configured")
    # Make sure the registry is open (e.g. Firebase was enabled after pairing).
    if device.firebase_config_version is None:
        await activate(store, device)
    token = await store.create_custom_token(device_uid(device.id), {"device_id": str(device.id), "role": "device"})
    return {
        "custom_token": token, "uid": device_uid(device.id), "device_path": f"devices/{device.id}",
        "database_url": settings.firebase_database_url or "", "web_api_key": settings.firebase_web_api_key,
    }
