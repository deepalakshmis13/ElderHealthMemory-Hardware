"""Request/response models for devices: caretaker side and device side."""

import re
from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import optional_text

DEVICE_UID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-:.]{5,63}$")
MAX_EVENTS_PER_BATCH = 50


# ---------------------------------------------------------------- caretaker side


class PairRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pairing_code: str = Field(..., min_length=6, max_length=7)
    label: str | None = Field(None, max_length=50)

    @field_validator("pairing_code")
    @classmethod
    def _code(cls, v: str) -> str:
        v = v.replace(" ", "").replace("-", "")
        if not re.fullmatch(r"\d{6}", v):
            raise ValueError("Enter the 6-digit code shown on the device")
        return v

    @field_validator("label")
    @classmethod
    def _label(cls, v: str | None) -> str | None:
        return optional_text(v)


class RevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(None, max_length=200)

    @field_validator("reason")
    @classmethod
    def _reason(cls, v: str | None) -> str | None:
        return optional_text(v)


class HeartbeatOut(BaseModel):
    at: datetime
    battery_pct: int | None
    wifi_rssi: int | None
    storage_free_kb: int | None
    queue_len: int
    time_valid: bool


class DeviceOut(BaseModel):
    """What the app shows about a device. Never includes tokens, codes or secrets."""

    id: str
    device_uid: str
    label: str | None
    status: str
    patient_id: str | None
    patient_name: str | None
    firmware_version: str | None
    online: bool
    connection: str  # online | offline | never_connected | revoked
    last_seen_at: datetime | None
    last_heartbeat: HeartbeatOut | None
    applied_config_version: int | None
    latest_config_version: int | None
    config_in_sync: bool | None
    sync_status: str  # up_to_date | pending_on_device | events_waiting | unknown | revoked
    last_event_at: datetime | None
    paired_at: datetime | None
    revoked_at: datetime | None
    revoke_reason: str | None


# ---------------------------------------------------------------- device side


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_uid: str
    firmware_version: str | None = Field(None, max_length=40)

    @field_validator("device_uid")
    @classmethod
    def _uid(cls, v: str) -> str:
        v = v.strip()
        if not DEVICE_UID_RE.match(v):
            raise ValueError("device_uid must be 6-64 characters: letters, digits, _ - : .")
        return v


class RegisterResponse(BaseModel):
    pairing_code: str  # show on the OLED
    expires_at: datetime
    claim_secret: str  # keep in memory; send to /claim
    poll_interval_s: int = 10


class ClaimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_uid: str = Field(..., max_length=64)
    claim_secret: str = Field(..., min_length=20, max_length=200)


class ClaimResponse(BaseModel):
    status: str  # waiting | paired
    device_id: str | None = None
    device_token: str | None = None  # returned only with status=paired
    patient_first_name: str | None = None
    poll_interval_s: int = 10


class ReminderSettings(BaseModel):
    snooze_minutes: int
    max_snoozes: int
    repeat_every_min: int
    max_repeats: int


class ConfigSchedule(BaseModel):
    schedule_id: str
    medication_id: str
    medication_name: str
    medication_strength: str | None
    dose_text: str
    instructions: str | None
    times: list[str]
    days_of_week: list[int]
    start_date: date
    end_date: date | None
    grace_minutes: int
    voice_recording_id: str | None = None  # Phase 5: approved family clip for this schedule (None = default)


class DeviceConfig(BaseModel):
    config_version: int
    server_time: datetime
    patient_first_name: str
    timezone: str
    language: str
    reminder: ReminderSettings
    schedules: list[ConfigSchedule]
    # Phase 5: every clip the device must hold: {recording_id, sha256, size_bytes, duration_s,
    # format, path}. Download each missing/changed one from GET /api/device/v1/audio/{id};
    # delete cached clips that are no longer listed.
    audio_manifest: list[dict] = []
    default_recording_id: str | None = None  # played when a schedule has no clip of its own


class DeviceEventType(str, Enum):
    """What a device may report. Never taken / skipped: a button press is not
    proof that a medicine was swallowed."""

    TRIGGERED = "triggered"
    ACKNOWLEDGED = "acknowledged"
    SNOOZED = "snoozed"
    NO_RESPONSE = "no_response"


class DeviceEventIn(BaseModel):
    # Lenient on purpose: each event is checked individually so one bad event
    # is reported back as rejected instead of failing the whole batch.
    model_config = ConfigDict(extra="ignore")

    event_id: str
    # Identify the dose by dose_key ("<schedule_id>|YYYY-MM-DD|HH:MM", computable offline
    # from the config) or by dose_id (from the upcoming-doses list). dose_key wins.
    dose_key: str | None = None
    dose_id: str | None = None
    type: str
    occurred_at: datetime
    config_version: int | None = None
    time_source: str | None = None


class EventBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: list[DeviceEventIn] = Field(..., min_length=1, max_length=MAX_EVENTS_PER_BATCH)


class FirebaseTokenOut(BaseModel):
    """Short-lived Firebase custom token for this device only (exchange it with
    Firebase Auth signInWithCustomToken). No service-account material is ever sent."""

    custom_token: str
    uid: str
    device_path: str
    database_url: str
    web_api_key: str | None
    expires_in: int = 3600


class DeviceCommandIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(..., pattern=r"^(sync_now|identify)$")


class DeviceCommandOut(BaseModel):
    command_id: str
    type: str
    created_at: datetime
    delivery: str  # firebase


class RejectedEvent(BaseModel):
    event_id: str
    reason: str


class EventBatchResult(BaseModel):
    accepted: list[str]
    duplicates: list[str]
    rejected: list[RejectedEvent]
    server_time: datetime


class HeartbeatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    battery_pct: int | None = Field(None, ge=0, le=100)
    wifi_rssi: int | None = Field(None, ge=-127, le=0)
    storage_free_kb: int | None = Field(None, ge=0)
    queue_len: int = Field(0, ge=0, le=100000)
    time_valid: bool = True
    config_version: int | None = Field(None, ge=0)
    firmware_version: str | None = Field(None, max_length=40)
    cached_recording_ids: list[str] = Field(default_factory=list, max_length=500)


class HeartbeatResult(BaseModel):
    server_time: datetime
    latest_config_version: int
    config_changed: bool


class DeviceDoseOut(BaseModel):
    dose_id: str
    dose_key: str
    schedule_id: str
    medication_id: str
    local_date: date
    local_time: str
    scheduled_at: datetime
    medication_name: str
    dose_text: str
    instructions: str | None
    status: str


class DeviceStatusOut(BaseModel):
    device_id: str
    status: str
    patient_first_name: str | None
    server_time: datetime
    latest_config_version: int | None
    applied_config_version: int | None
    config_in_sync: bool | None
    last_seen_at: datetime | None
    queue_len_reported: int | None
    last_event_at: datetime | None
