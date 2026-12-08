"""Dose tracking (spec: `dose_records` + `adherence_events`).

- `DoseRecord`: one row per planned dose, holding its latest status for fast
  dashboards. Its `dose_key` (schedule id | local date | local time) is unique,
  so generating the same dose twice is impossible.
- `AdherenceEvent`: append-only history of everything that happened to a dose:
  who, when, from where. Never edited.

Safety rules encoded here:
- "acknowledged" (saw the reminder) is a different status from "taken" and never
  turns into "taken" by itself.
- "taken" is always a REPORT: `report_kind` says whether the patient reported it
  (self_reported) or a caretaker did (caregiver_reported). It is not verified ingestion.
- Sync state belongs to events, not doses (spec): events carry occurred_at,
  received_at and sync_status. App and system events are synced on arrival;
  "pending" exists only on a device's local queue (Phase 4).
"""

from datetime import date, datetime
from enum import Enum

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel

from app.core.time import utcnow


class DoseStatus(str, Enum):
    SCHEDULED = "scheduled"
    TRIGGERED = "triggered"  # reminder shown/played (device, Phase 4)
    SNOOZED = "snoozed"
    ACKNOWLEDGED = "acknowledged"  # reminder seen; NOT the same as taken
    TAKEN = "taken"  # reported taken (self or caregiver), not verified
    SKIPPED = "skipped"
    MISSED = "missed"  # nothing recorded within the grace window


class EventType(str, Enum):
    TRIGGERED = "triggered"
    SNOOZED = "snoozed"
    ACKNOWLEDGED = "acknowledged"
    TAKEN = "taken"
    SKIPPED = "skipped"
    MISSED = "missed"
    NO_RESPONSE = "no_response"  # device: reminder repeated, nobody pressed (Phase 4)


class EventSource(str, Enum):
    APP = "app"
    SYSTEM = "system"
    DEVICE = "device"  # Phase 4


class ReportKind(str, Enum):
    SELF_REPORTED = "self_reported"
    CAREGIVER_REPORTED = "caregiver_reported"
    SYSTEM = "system"
    DEVICE = "device"


class SyncStatus(str, Enum):
    PENDING = "pending"  # only meaningful on a device's local queue (Phase 4)
    SYNCED = "synced"


# Which status changes are allowed. Terminal: taken, skipped.
# "missed" can still become taken/skipped: a late report (e.g. device events
# arriving after a Wi-Fi outage, or a caretaker recording what happened).
ALLOWED_TRANSITIONS: dict[DoseStatus, frozenset[DoseStatus]] = {
    DoseStatus.SCHEDULED: frozenset({
        DoseStatus.TRIGGERED, DoseStatus.SNOOZED, DoseStatus.ACKNOWLEDGED,
        DoseStatus.TAKEN, DoseStatus.SKIPPED, DoseStatus.MISSED,
    }),
    DoseStatus.TRIGGERED: frozenset({
        DoseStatus.SNOOZED, DoseStatus.ACKNOWLEDGED, DoseStatus.TAKEN, DoseStatus.SKIPPED, DoseStatus.MISSED,
    }),
    DoseStatus.SNOOZED: frozenset({
        DoseStatus.TRIGGERED, DoseStatus.SNOOZED, DoseStatus.ACKNOWLEDGED,
        DoseStatus.TAKEN, DoseStatus.SKIPPED, DoseStatus.MISSED,
    }),
    DoseStatus.ACKNOWLEDGED: frozenset({DoseStatus.TAKEN, DoseStatus.SKIPPED}),
    DoseStatus.MISSED: frozenset({DoseStatus.TAKEN, DoseStatus.SKIPPED}),
    DoseStatus.TAKEN: frozenset(),
    DoseStatus.SKIPPED: frozenset(),
}

# Statuses the missed-dose rule applies to (no human response yet).
UNANSWERED = (DoseStatus.SCHEDULED, DoseStatus.TRIGGERED, DoseStatus.SNOOZED)


class DoseRecord(Document):
    dose_key: str  # "<schedule_id>|YYYY-MM-DD|HH:MM" (local date and time)
    patient_id: PydanticObjectId
    schedule_id: PydanticObjectId
    medication_id: PydanticObjectId
    local_date: date
    local_time: str
    timezone: str
    scheduled_at: datetime  # UTC
    missed_after: datetime  # UTC: scheduled_at + grace
    # Snapshot at generation time, so later medication edits never rewrite history.
    medication_name: str
    medication_strength: str | None = None
    dose_text: str
    instructions: str | None = None
    status: DoseStatus = DoseStatus.SCHEDULED
    status_at: datetime = Field(default_factory=utcnow)
    snooze_count: int = 0
    snoozed_until: datetime | None = None
    resolved_at: datetime | None = None  # when it became taken / skipped / missed
    created_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "dose_records"
        indexes = [
            IndexModel([("dose_key", pymongo.ASCENDING)], unique=True, name="dose_key_unique"),
            IndexModel([("patient_id", pymongo.ASCENDING), ("scheduled_at", pymongo.ASCENDING)], name="patient_time"),
            IndexModel([("status", pymongo.ASCENDING), ("missed_after", pymongo.ASCENDING)], name="status_missed_after"),
            IndexModel([("schedule_id", pymongo.ASCENDING), ("scheduled_at", pymongo.ASCENDING)], name="schedule_time"),
        ]


class AdherenceEvent(Document):
    event_id: str  # unique; client-supplied for idempotent retries (device in Phase 4)
    dose_id: PydanticObjectId
    dose_key: str
    patient_id: PydanticObjectId
    type: EventType
    status_before: DoseStatus
    status_after: DoseStatus
    occurred_at: datetime
    received_at: datetime = Field(default_factory=utcnow)
    source: EventSource
    report_kind: ReportKind
    actor_user_id: PydanticObjectId | None = None
    actor_role: str | None = None  # caretaker | self | system | device
    note: str | None = None
    sync_status: SyncStatus = SyncStatus.SYNCED
    device_id: PydanticObjectId | None = None  # Phase 4
    config_version: int | None = None  # Phase 4
    time_source: str = "server"  # server | ntp | rtc

    class Settings:
        name = "adherence_events"
        indexes = [
            IndexModel([("event_id", pymongo.ASCENDING)], unique=True, name="event_id_unique"),
            IndexModel([("dose_id", pymongo.ASCENDING), ("occurred_at", pymongo.ASCENDING)], name="dose_time"),
            IndexModel([("patient_id", pymongo.ASCENDING), ("occurred_at", pymongo.DESCENDING)], name="patient_time"),
        ]
