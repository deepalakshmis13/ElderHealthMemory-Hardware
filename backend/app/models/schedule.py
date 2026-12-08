"""`schedules` collection: when a medication should be taken.

Times are wall-clock times ("07:00") in the patient's time zone; each planned
dose is converted to UTC when it is generated (see app/services/dose_service.py).
"""

from datetime import date, datetime
from enum import Enum

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel

from app.core.time import utcnow


class ScheduleStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"


class Schedule(Document):
    patient_id: PydanticObjectId
    medication_id: PydanticObjectId
    times: list[str]  # sorted, unique "HH:MM" (24 h) in the patient's time zone
    days_of_week: list[int]  # 0 = Monday ... 6 = Sunday, sorted, unique
    start_date: date
    end_date: date | None = None
    grace_minutes: int = 60  # after this, an unrecorded dose becomes "missed"
    status: ScheduleStatus = ScheduleStatus.ACTIVE
    # Phase 5: approved family voice clip played by the device for this schedule (None = default clip)
    voice_recording_id: PydanticObjectId | None = None
    # Doses have been generated up to this instant (UTC). Lets the job catch up after downtime.
    generated_until: datetime | None = None
    created_by: PydanticObjectId
    updated_by: PydanticObjectId
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "schedules"
        indexes = [
            IndexModel([("patient_id", pymongo.ASCENDING), ("status", pymongo.ASCENDING)], name="patient_status"),
            IndexModel([("medication_id", pymongo.ASCENDING)], name="medication_id"),
        ]
