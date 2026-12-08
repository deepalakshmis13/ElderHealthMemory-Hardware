"""Phase 8: mental wellbeing.

- `mood_checkins`: one per patient per local day (a second check-in that day updates it).
- `journal_entries`: written by the patient (typed, or spoken and transcribed in the browser),
  optionally with a voice recording. Visibility is chosen by the patient.
- `wellbeing_activities`: breathing exercises and positive messages the patient completed.
- `wellbeing_flags`: transparent, rule-based prompts for the caretaker's attention. They are
  NEVER a diagnosis; each one stores which rule fired and which entries caused it.
"""

from datetime import date, datetime
from enum import Enum

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import BaseModel, Field
from pymongo import IndexModel

from app.core.time import utcnow


class MoodCheckin(Document):
    patient_id: PydanticObjectId
    local_date: date  # in the patient's time zone
    mood: int  # 1 (very low) .. 5 (very good)
    note: str | None = None  # visible to the patient and the managing caretaker, not guardians
    created_by: PydanticObjectId
    source: str = "self"
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "mood_checkins"
        indexes = [
            IndexModel([("patient_id", pymongo.ASCENDING), ("local_date", pymongo.ASCENDING)],
                       name="patient_day", unique=True),
        ]


class JournalVisibility(str, Enum):
    PRIVATE = "private"  # only the patient
    CARETAKER = "caretaker"  # patient + managing caretaker
    CARE_TEAM = "care_team"  # + guardians who have `view_journal`


class TranscriptSource(str, Enum):
    TYPED = "typed"
    BROWSER_SPEECH = "browser_speech"  # browser speech recognition, edited/confirmed by the patient


class JournalEntry(Document):
    patient_id: PydanticObjectId
    author_id: PydanticObjectId
    text: str
    transcript_source: TranscriptSource = TranscriptSource.TYPED
    visibility: JournalVisibility = JournalVisibility.PRIVATE
    audio_key: str | None = None
    audio_duration_s: float | None = None
    deleted: bool = False
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "journal_entries"
        indexes = [
            IndexModel([("patient_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)], name="patient_created"),
        ]


class ActivityType(str, Enum):
    BREATHING = "breathing"
    MESSAGE = "message"


class WellbeingActivity(Document):
    patient_id: PydanticObjectId
    type: ActivityType
    duration_s: int = 0
    completed_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "wellbeing_activities"
        indexes = [
            IndexModel([("patient_id", pymongo.ASCENDING), ("completed_at", pymongo.DESCENDING)], name="patient_completed"),
        ]


class FlagSeverity(str, Enum):
    ATTENTION = "attention"  # worth a gentle check-in
    URGENT = "urgent"  # the patient asked for help


class FlagStatus(str, Enum):
    OPEN = "open"
    REVIEWED = "reviewed"


class Evidence(BaseModel):
    kind: str  # mood | dose | help_request | last_activity
    ref_id: str | None = None
    date: str | None = None
    detail: str


class WellbeingFlag(Document):
    patient_id: PydanticObjectId
    rule_id: str  # W1 | W2 | W3 | HELP
    severity: FlagSeverity
    title: str
    explanation: str
    evidence: list[Evidence]
    evidence_key: str  # same rule + same evidence never raises a second flag
    status: FlagStatus = FlagStatus.OPEN
    reviewed_by: PydanticObjectId | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "wellbeing_flags"
        indexes = [
            IndexModel([("patient_id", pymongo.ASCENDING), ("status", pymongo.ASCENDING)], name="patient_status"),
            IndexModel([("patient_id", pymongo.ASCENDING), ("rule_id", pymongo.ASCENDING),
                        ("evidence_key", pymongo.ASCENDING)], name="rule_evidence", unique=True),
        ]
