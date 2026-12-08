"""Phase 5 request/response models (family voice reminders)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.voice import VoiceRecording, VoiceStatus
from app.schemas.common import optional_text


class VoiceOut(BaseModel):
    id: str
    patient_id: str
    title: str
    status: VoiceStatus
    creator_role: str
    created_by_me: bool
    created_by_name: str | None
    is_default: bool
    duration_s: float
    size_bytes: int
    device_format: str
    assigned_schedule_ids: list[str]
    on_device: bool  # a paired device reported this clip as cached
    reject_reason: str | None
    created_at: datetime
    approved_at: datetime | None

    @classmethod
    def build(cls, v: VoiceRecording, *, me, names: dict, assigned: list[str], cached: set[str]) -> "VoiceOut":  # noqa: ANN001
        return cls(
            id=str(v.id), patient_id=str(v.patient_id), title=v.title, status=v.status, creator_role=v.creator_role,
            created_by_me=v.created_by == me, created_by_name=names.get(v.created_by), is_default=v.is_default,
            duration_s=v.duration_s, size_bytes=v.size_bytes, device_format=v.device_format,
            assigned_schedule_ids=assigned, on_device=str(v.id) in cached, reject_reason=v.reject_reason,
            created_at=v.created_at, approved_at=v.approved_at,
        )


class RejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(None, max_length=300)

    @field_validator("reason")
    @classmethod
    def _r(cls, v: str | None) -> str | None:
        return optional_text(v)


class AssignRequest(BaseModel):
    """`recording_id: null` removes the clip (the device then plays the default clip)."""

    model_config = ConfigDict(extra="forbid")

    recording_id: str | None = Field(None, min_length=24, max_length=24)


class VoiceLimits(BaseModel):
    max_seconds: float
    max_approved: int
    approved_count: int
    max_upload_mb: int
    device_format: str
    device_bytes_per_clip_max: int
