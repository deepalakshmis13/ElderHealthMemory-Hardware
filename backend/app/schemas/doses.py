"""Request/response models for doses, adherence events and alerts."""

from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.dose import DoseStatus, EventType
from app.schemas.common import optional_text


class AppEventType(str, Enum):
    """Event types a person may record through the app. `triggered` comes only
    from a device, `missed` only from the system."""

    TAKEN = "taken"
    SKIPPED = "skipped"
    ACKNOWLEDGED = "acknowledged"
    SNOOZED = "snoozed"


class EventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: AppEventType
    note: str | None = Field(None, max_length=300)
    # Optional idempotency key: re-sending the same event_id never records twice.
    event_id: str | None = Field(None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")

    @field_validator("note")
    @classmethod
    def _note(cls, v: str | None) -> str | None:
        return optional_text(v)


class LastReport(BaseModel):
    type: EventType
    occurred_at: datetime
    actor_name: str | None
    actor_role: str | None
    report_kind: str


class DoseOut(BaseModel):
    id: str
    dose_key: str
    patient_id: str
    schedule_id: str
    medication_id: str
    # None when the viewer lacks view_medications (guardians): medicine details are hidden.
    medication_name: str | None
    medication_strength: str | None
    dose_text: str | None
    instructions: str | None
    local_date: date
    local_time: str
    timezone: str
    scheduled_at: datetime
    status: DoseStatus
    status_at: datetime
    snooze_count: int
    snoozed_until: datetime | None
    last_report: LastReport | None
    allowed_actions: list[AppEventType]
    # Phase 4: past the grace window, but the patient's reminder device has not synced
    # since, so the dose is shown as "Unknown - device offline" instead of missed.
    awaiting_device: bool = False


class DoseListOut(BaseModel):
    timezone: str
    today: date
    date_from: date
    date_to: date
    doses: list[DoseOut]


class EventOut(BaseModel):
    event_id: str
    type: EventType
    status_before: DoseStatus
    status_after: DoseStatus
    occurred_at: datetime
    received_at: datetime
    source: str
    report_kind: str
    actor_name: str | None
    actor_role: str | None
    note: str | None
    sync_status: str


class EventResult(BaseModel):
    dose: DoseOut
    event: EventOut
    duplicate: bool = False
