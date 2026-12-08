"""Phase 5: `voice_recordings` (family voice reminder clips).

Life cycle: guardian recordings start `pending_approval`; the managing caretaker approves or
rejects them. Caretaker recordings are approved immediately. Only APPROVED clips that are
assigned to an active schedule (or set as the patient's default clip) are sent to the device.
Deleting keeps the metadata (status `deleted`, files removed) for the audit trail.
"""

from datetime import datetime
from enum import Enum

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel

from app.core.time import utcnow


class VoiceStatus(str, Enum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    DELETED = "deleted"


class VoiceRecording(Document):
    patient_id: PydanticObjectId
    created_by: PydanticObjectId
    creator_role: str  # caretaker | guardian
    title: str
    status: VoiceStatus
    is_default: bool = False  # played when a schedule has no clip of its own
    # Device clip (what the ESP32 downloads and plays)
    device_key: str | None = None
    device_format: str
    size_bytes: int
    sha256: str
    duration_s: float
    # Original upload, kept privately for re-processing
    original_key: str | None = None
    original_size_bytes: int
    original_sample_rate: int
    original_channels: int
    approved_by: PydanticObjectId | None = None
    approved_at: datetime | None = None
    rejected_by: PydanticObjectId | None = None
    rejected_at: datetime | None = None
    reject_reason: str | None = None
    deleted_by: PydanticObjectId | None = None
    deleted_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "voice_recordings"
        indexes = [
            IndexModel([("patient_id", pymongo.ASCENDING), ("status", pymongo.ASCENDING)], name="patient_status"),
            IndexModel([("patient_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)], name="patient_created"),
        ]
