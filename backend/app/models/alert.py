"""`alerts` collection: in-app alerts for the care team.

Phase 3 created missed-dose alerts. Phase 6 adds the other types, a shared status
(open -> acknowledged -> resolved / dismissed) and per-user "read".

Who sees an alert is decided at read time from memberships (see alert_service):
managing caretakers see everything; guardians need `receive_alerts` plus the
permission each type requires, and get a reduced message.

Duplicates:
- `dedupe_key` (unique, permanent): one alert per event, e.g. one per missed dose.
- `active_key` (unique while set): one UNRESOLVED alert per ongoing condition, e.g.
  "device offline|<device>". It is removed when the alert is resolved or dismissed,
  so the same condition can raise a new alert later.
"""

from datetime import datetime
from enum import Enum

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import BaseModel, Field
from pymongo import IndexModel

from app.core.time import utcnow


class AlertType(str, Enum):
    MISSED_DOSE = "missed_dose"
    LOW_ADHERENCE = "low_adherence"
    DEVICE_OFFLINE = "device_offline"
    DEVICE_CLOCK = "device_clock"
    DEVICE_BATTERY = "device_battery"
    WELLBEING = "wellbeing"
    HELP_REQUEST = "help_request"


class AlertSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    URGENT = "urgent"


class AlertStatus(str, Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"  # a caretaker is handling it
    RESOLVED = "resolved"
    DISMISSED = "dismissed"  # not needed / false alarm


ACTIVE_STATUSES = (AlertStatus.OPEN, AlertStatus.ACKNOWLEDGED)


class AlertAck(BaseModel):
    user_id: PydanticObjectId
    at: datetime


class Alert(Document):
    patient_id: PydanticObjectId
    type: AlertType
    severity: AlertSeverity
    dedupe_key: str
    active_key: str | None = None
    # missed dose
    dose_id: PydanticObjectId | None = None
    local_date: str | None = None
    local_time: str | None = None
    medication_name: str | None = None
    # other sources
    device_id: PydanticObjectId | None = None
    flag_id: PydanticObjectId | None = None
    facts: dict = Field(default_factory=dict)  # numbers / labels used to build messages (never journal text)
    required_permission: str = "receive_alerts"
    # lifecycle
    status: AlertStatus = AlertStatus.OPEN
    read_by: list[AlertAck] = Field(default_factory=list)
    acknowledged_by: list[AlertAck] = Field(default_factory=list)  # Phase 3 per-user "seen"; treated as read
    acknowledged_at: datetime | None = None
    acknowledged_user: PydanticObjectId | None = None
    resolved_at: datetime | None = None
    resolved_by: PydanticObjectId | None = None  # None with resolved_at = resolved automatically
    resolution_note: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "alerts"
        indexes = [
            IndexModel([("dedupe_key", pymongo.ASCENDING)], unique=True, name="dedupe_key_unique"),
            IndexModel([("active_key", pymongo.ASCENDING)], unique=True, name="active_key_unique",
                       partialFilterExpression={"active_key": {"$type": "string"}}),
            IndexModel([("patient_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)], name="patient_created"),
            IndexModel([("patient_id", pymongo.ASCENDING), ("status", pymongo.ASCENDING)], name="patient_status"),
        ]
