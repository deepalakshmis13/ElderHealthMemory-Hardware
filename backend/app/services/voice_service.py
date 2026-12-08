"""Phase 5: family voice reminders.

Permissions (server-side):
- Record/upload: `record_voice` (managing caretaker always; guardians if granted). The patient's
  own account cannot record.
- Guardian clips start `pending_approval`; caretaker clips are approved at once.
- Approve / reject / assign to a schedule / set default: managing caretaker (`manage`).
- List / play: the managing caretaker sees every clip; a guardian sees only their own.
- Delete: the managing caretaker, or the guardian who recorded it.

Device side: only APPROVED clips that are assigned to an active schedule or set as the
default reach the device (config `audio_manifest`), and the device can download only clips
in its own patient's manifest.
"""

import hashlib
import logging

from beanie import PydanticObjectId
from beanie.operators import In
from fastapi import UploadFile, status

from app.config import get_settings
from app.core.errors import AppError
from app.core.permissions import membership_allows, require_patient_permission
from app.core.time import utcnow
from app.models.device import Device, DeviceStatus
from app.models.patient_membership import MembershipRole, Permission
from app.models.schedule import Schedule, ScheduleStatus
from app.models.user import User
from app.models.voice import VoiceRecording, VoiceStatus
from app.schemas.medications import ScheduleOut
from app.schemas.voice import AssignRequest, RejectRequest, VoiceLimits, VoiceOut
from app.services import audit, audio, storage
from app.services.medication_service import _bump_config_version, _get_med, _get_schedule, _patient

logger = logging.getLogger(__name__)


def _err(code: int, error: str, message: str) -> AppError:
    return AppError(code, error, message)


def _is_manager(m) -> bool:  # noqa: ANN001
    return membership_allows(m, Permission.MANAGE)


async def _get(patient_id: PydanticObjectId, recording_id: PydanticObjectId) -> VoiceRecording:
    v = await VoiceRecording.get(recording_id)
    if v is None or v.patient_id != patient_id or v.status == VoiceStatus.DELETED:
        raise _err(status.HTTP_404_NOT_FOUND, "recording_not_found", "Voice recording not found.")
    return v


async def _approved_count(patient_id: PydanticObjectId) -> int:
    return await VoiceRecording.find(VoiceRecording.patient_id == patient_id,
                                     VoiceRecording.status == VoiceStatus.APPROVED).count()


async def _outs(user: User, patient_id: PydanticObjectId, recs: list[VoiceRecording]) -> list[VoiceOut]:
    schedules = await Schedule.find(Schedule.patient_id == patient_id, Schedule.voice_recording_id != None).to_list()  # noqa: E711
    assigned: dict = {}
    for s in schedules:
        assigned.setdefault(s.voice_recording_id, []).append(str(s.id))
    cached: set[str] = set()
    for d in await Device.find(Device.patient_id == patient_id, Device.status == DeviceStatus.PAIRED).to_list():
        if d.last_heartbeat:
            cached |= set(d.last_heartbeat.cached_recording_ids)
    creators = {v.created_by for v in recs}
    names = {u.id: u.name for u in await User.find(In(User.id, list(creators))).to_list()}
    return [VoiceOut.build(v, me=user.id, names=names, assigned=assigned.get(v.id, []), cached=cached) for v in recs]


# ---------------------------------------------------------------- recording


async def upload(user: User, patient_id: PydanticObjectId, title: str, file: UploadFile) -> VoiceOut:
    m = await require_patient_permission(user, patient_id, Permission.RECORD_VOICE)
    settings = get_settings()
    manager = _is_manager(m)
    title = " ".join((title or "").split())
    if not 1 <= len(title) <= 80:
        raise _err(status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_error", "Give the message a short title (1–80 characters).")
    limit = settings.voice_upload_max_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise _err(status.HTTP_413_CONTENT_TOO_LARGE, "file_too_large",
                   f"The recording is larger than {settings.voice_upload_max_mb} MB.")
    if not data:
        raise _err(status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_error", "The recording is empty.")
    if manager:
        if await _approved_count(patient_id) >= settings.voice_max_approved_per_patient:
            raise _err(status.HTTP_409_CONFLICT, "voice_limit_reached",
                       f"This patient already has {settings.voice_max_approved_per_patient} approved messages, "
                       "the most the reminder device can store. Delete one first.")
    else:
        pending = await VoiceRecording.find(VoiceRecording.patient_id == patient_id,
                                            VoiceRecording.status == VoiceStatus.PENDING_APPROVAL).count()
        if pending >= settings.voice_max_pending_per_patient:
            raise _err(status.HTTP_409_CONFLICT, "voice_pending_limit",
                       "There are already many messages waiting for the caretaker's approval. Please wait.")
    try:
        clip = audio.to_device_clip(data)
    except audio.AudioError as exc:
        raise _err(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_audio", str(exc)) from exc

    vid = PydanticObjectId()
    base = f"patients/{patient_id}/voice/{vid}"
    storage.save_bytes(f"{base}/original.wav", data)
    storage.save_bytes(f"{base}/device.wav", clip.wav)
    now = utcnow()
    v = VoiceRecording(
        id=vid, patient_id=patient_id, created_by=user.id,  # type: ignore[arg-type]
        creator_role="caretaker" if m.role == MembershipRole.CARETAKER else "guardian", title=title,
        status=VoiceStatus.APPROVED if manager else VoiceStatus.PENDING_APPROVAL,
        device_key=f"{base}/device.wav", device_format=audio.DEVICE_FORMAT, size_bytes=len(clip.wav),
        sha256=hashlib.sha256(clip.wav).hexdigest(), duration_s=clip.duration_s,
        original_key=f"{base}/original.wav", original_size_bytes=len(data),
        original_sample_rate=clip.original_rate, original_channels=clip.original_channels,
        approved_by=user.id if manager else None, approved_at=now if manager else None,  # type: ignore[arg-type]
    )
    await v.insert()
    await audit.record(actor_id=user.id, action="voice.uploaded", target_type="voice_recording",  # type: ignore[arg-type]
                       target_id=v.id, patient_id=patient_id,  # type: ignore[arg-type]
                       after={"status": v.status.value, "duration_s": v.duration_s, "sha256": v.sha256})
    return (await _outs(user, patient_id, [v]))[0]


async def list_recordings(user: User, patient_id: PydanticObjectId) -> list[VoiceOut]:
    m = await require_patient_permission(user, patient_id, Permission.RECORD_VOICE)
    q = [VoiceRecording.patient_id == patient_id, VoiceRecording.status != VoiceStatus.DELETED]
    if not _is_manager(m):
        q.append(VoiceRecording.created_by == user.id)
    recs = await VoiceRecording.find(*q).sort("-created_at").to_list()
    return await _outs(user, patient_id, recs)


async def limits(user: User, patient_id: PydanticObjectId) -> VoiceLimits:
    await require_patient_permission(user, patient_id, Permission.RECORD_VOICE)
    s = get_settings()
    return VoiceLimits(max_seconds=audio.MAX_SECONDS, max_approved=s.voice_max_approved_per_patient,
                       approved_count=await _approved_count(patient_id), max_upload_mb=s.voice_upload_max_mb,
                       device_format=audio.DEVICE_FORMAT, device_bytes_per_clip_max=audio.MAX_DEVICE_BYTES)


async def play(user: User, patient_id: PydanticObjectId, recording_id: PydanticObjectId) -> bytes:
    m = await require_patient_permission(user, patient_id, Permission.RECORD_VOICE)
    v = await _get(patient_id, recording_id)
    if not _is_manager(m) and v.created_by != user.id:
        raise _err(status.HTTP_404_NOT_FOUND, "recording_not_found", "Voice recording not found.")
    return storage.read_bytes(v.device_key)  # type: ignore[arg-type]


# ---------------------------------------------------------------- approval


async def approve(user: User, patient_id: PydanticObjectId, recording_id: PydanticObjectId) -> VoiceOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    v = await _get(patient_id, recording_id)
    if v.status != VoiceStatus.PENDING_APPROVAL:
        raise _err(status.HTTP_409_CONFLICT, "not_pending", "Only messages waiting for approval can be approved.")
    limit = get_settings().voice_max_approved_per_patient
    if await _approved_count(patient_id) >= limit:
        raise _err(status.HTTP_409_CONFLICT, "voice_limit_reached",
                   f"{limit} messages are already approved, the most the device can store. Delete one first.")
    res = await VoiceRecording.get_pymongo_collection().update_one(
        {"_id": v.id, "status": VoiceStatus.PENDING_APPROVAL.value},
        {"$set": {"status": VoiceStatus.APPROVED.value, "approved_by": user.id, "approved_at": utcnow(),
                  "updated_at": utcnow()}})
    if res.modified_count != 1:
        raise _err(status.HTTP_409_CONFLICT, "not_pending", "This message was changed at the same moment.")
    await audit.record(actor_id=user.id, action="voice.approved", target_type="voice_recording",  # type: ignore[arg-type]
                       target_id=v.id, patient_id=patient_id)  # type: ignore[arg-type]
    return (await _outs(user, patient_id, [await _get(patient_id, recording_id)]))[0]


async def reject(user: User, patient_id: PydanticObjectId, recording_id: PydanticObjectId,
                 data: RejectRequest) -> VoiceOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    v = await _get(patient_id, recording_id)
    if v.status != VoiceStatus.PENDING_APPROVAL:
        raise _err(status.HTTP_409_CONFLICT, "not_pending", "Only messages waiting for approval can be rejected.")
    v.status, v.rejected_by, v.rejected_at, v.reject_reason = VoiceStatus.REJECTED, user.id, utcnow(), data.reason
    v.updated_at = utcnow()
    await v.save()
    await audit.record(actor_id=user.id, action="voice.rejected", target_type="voice_recording",  # type: ignore[arg-type]
                       target_id=v.id, patient_id=patient_id, after={"reason": data.reason})  # type: ignore[arg-type]
    return (await _outs(user, patient_id, [v]))[0]


async def delete(user: User, patient_id: PydanticObjectId, recording_id: PydanticObjectId) -> None:
    m = await require_patient_permission(user, patient_id, Permission.RECORD_VOICE)
    v = await _get(patient_id, recording_id)
    if not _is_manager(m) and v.created_by != user.id:
        raise _err(status.HTTP_404_NOT_FOUND, "recording_not_found", "Voice recording not found.")
    was_on_device = v.status == VoiceStatus.APPROVED
    unassigned = await Schedule.get_pymongo_collection().update_many(
        {"patient_id": patient_id, "voice_recording_id": v.id}, {"$set": {"voice_recording_id": None}})
    for key in (v.device_key, v.original_key):
        if key:
            storage.delete(key)
    v.status, v.is_default, v.deleted_by, v.deleted_at = VoiceStatus.DELETED, False, user.id, utcnow()
    v.device_key = v.original_key = None
    v.updated_at = utcnow()
    await v.save()
    if was_on_device:
        await _bump_config_version(patient_id)  # devices drop the file on their next sync
    await audit.record(actor_id=user.id, action="voice.deleted", target_type="voice_recording",  # type: ignore[arg-type]
                       target_id=v.id, patient_id=patient_id,  # type: ignore[arg-type]
                       after={"schedules_unassigned": unassigned.modified_count})


# ---------------------------------------------------------------- assignment


async def _approved(patient_id: PydanticObjectId, rid: str | None) -> VoiceRecording | None:
    if rid is None:
        return None
    try:
        v = await _get(patient_id, PydanticObjectId(rid))
    except Exception as exc:
        raise _err(status.HTTP_404_NOT_FOUND, "recording_not_found", "Voice recording not found.") from exc
    if v.status != VoiceStatus.APPROVED:
        raise _err(status.HTTP_409_CONFLICT, "not_approved", "Only approved messages can be used for reminders.")
    return v


async def assign_to_schedule(user: User, patient_id: PydanticObjectId, schedule_id: PydanticObjectId,
                             data: AssignRequest) -> ScheduleOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    patient = await _patient(patient_id)
    s = await _get_schedule(patient_id, schedule_id)
    med = await _get_med(patient_id, s.medication_id)
    v = await _approved(patient_id, data.recording_id)
    before = str(s.voice_recording_id) if s.voice_recording_id else None
    s.voice_recording_id = v.id if v else None
    s.updated_at, s.updated_by = utcnow(), user.id  # type: ignore[assignment]
    await s.save()
    await _bump_config_version(patient_id)
    await audit.record(actor_id=user.id, action="schedule.voice_assigned", target_type="schedule",  # type: ignore[arg-type]
                       target_id=s.id, patient_id=patient_id,  # type: ignore[arg-type]
                       before={"voice_recording_id": before}, after={"voice_recording_id": data.recording_id})
    return ScheduleOut.build(s, med, patient.timezone)


async def set_default(user: User, patient_id: PydanticObjectId, data: AssignRequest) -> list[VoiceOut]:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    v = await _approved(patient_id, data.recording_id)
    coll = VoiceRecording.get_pymongo_collection()
    await coll.update_many({"patient_id": patient_id, "is_default": True}, {"$set": {"is_default": False}})
    if v:
        await coll.update_one({"_id": v.id}, {"$set": {"is_default": True}})
    await _bump_config_version(patient_id)
    await audit.record(actor_id=user.id, action="voice.default_set", target_type="patient",  # type: ignore[arg-type]
                       target_id=patient_id, patient_id=patient_id, after={"recording_id": data.recording_id})
    return await list_recordings(user, patient_id)


# ---------------------------------------------------------------- device side


async def device_clips(patient_id: PydanticObjectId) -> tuple[dict[PydanticObjectId, VoiceRecording], VoiceRecording | None]:
    """Approved clips the device needs: assigned to an active schedule, plus the default."""
    schedules = await Schedule.find(Schedule.patient_id == patient_id, Schedule.status == ScheduleStatus.ACTIVE,
                                    Schedule.voice_recording_id != None).to_list()  # noqa: E711
    wanted = {s.voice_recording_id for s in schedules}
    recs = await VoiceRecording.find(VoiceRecording.patient_id == patient_id,
                                     VoiceRecording.status == VoiceStatus.APPROVED).to_list()
    default = next((r for r in recs if r.is_default), None)
    clips = {r.id: r for r in recs if r.id in wanted or r is default}
    return clips, default  # type: ignore[return-value]


def manifest_entry(v: VoiceRecording) -> dict:
    return {"recording_id": str(v.id), "sha256": v.sha256, "size_bytes": v.size_bytes,
            "duration_s": v.duration_s, "format": v.device_format, "path": f"/api/device/v1/audio/{v.id}"}


async def device_audio(device: Device, recording_id: str) -> VoiceRecording:
    try:
        rid = PydanticObjectId(recording_id)
    except Exception as exc:
        raise _err(status.HTTP_404_NOT_FOUND, "recording_not_found", "Clip not found.") from exc
    clips, _ = await device_clips(device.patient_id)  # type: ignore[arg-type]
    v = clips.get(rid)
    if v is None or not v.device_key:  # not this patient's, not approved, or not needed by the config
        raise _err(status.HTTP_404_NOT_FOUND, "recording_not_found", "Clip not found.")
    return v
