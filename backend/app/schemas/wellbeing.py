"""Phase 8 request/response models."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.wellbeing import (
    ActivityType,
    Evidence,
    FlagSeverity,
    FlagStatus,
    JournalEntry,
    JournalVisibility,
    MoodCheckin,
    TranscriptSource,
    WellbeingFlag,
)
from app.schemas.common import optional_text


class MoodIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mood: int = Field(..., ge=1, le=5)
    note: str | None = Field(None, max_length=500)

    @field_validator("note")
    @classmethod
    def _n(cls, v: str | None) -> str | None:
        return optional_text(v)


class MoodOut(BaseModel):
    id: str
    local_date: date
    mood: int
    label: str
    note: str | None  # None for viewers who may not see notes (guardians)
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(cls, m: MoodCheckin, label: str, show_note: bool) -> "MoodOut":
        return cls(id=str(m.id), local_date=m.local_date, mood=m.mood, label=label,
                   note=m.note if show_note else None, created_at=m.created_at, updated_at=m.updated_at)


class MoodResult(BaseModel):
    checkin: MoodOut
    reply: str
    message: str


class TodayOut(BaseModel):
    local_date: date
    message: str
    mood_today: MoodOut | None
    breathing: list[dict]
    help_contacts: list[dict]
    disclaimer: str


class JournalUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str | None = Field(None, max_length=5000)
    visibility: JournalVisibility | None = None


class JournalOut(BaseModel):
    id: str
    text: str
    transcript_source: TranscriptSource
    visibility: JournalVisibility
    has_audio: bool
    audio_duration_s: float | None
    is_mine: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(cls, e: JournalEntry, me) -> "JournalOut":  # noqa: ANN001
        return cls(id=str(e.id), text=e.text, transcript_source=e.transcript_source, visibility=e.visibility,
                   has_audio=bool(e.audio_key), audio_duration_s=e.audio_duration_s, is_mine=e.author_id == me,
                   created_at=e.created_at, updated_at=e.updated_at)


class ActivityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: ActivityType
    duration_s: int = Field(0, ge=0, le=3600)


class HelpIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(None, max_length=300)

    @field_validator("note")
    @classmethod
    def _n(cls, v: str | None) -> str | None:
        return optional_text(v)


class HelpResult(BaseModel):
    message: str
    help_contacts: list[dict]


class FlagOut(BaseModel):
    id: str
    rule_id: str
    severity: FlagSeverity
    title: str
    explanation: str
    evidence: list[Evidence]
    status: FlagStatus
    created_at: datetime
    updated_at: datetime
    reviewed_at: datetime | None
    review_note: str | None

    @classmethod
    def build(cls, f: WellbeingFlag) -> "FlagOut":
        return cls(id=str(f.id), rule_id=f.rule_id, severity=f.severity, title=f.title, explanation=f.explanation,
                   evidence=f.evidence, status=f.status, created_at=f.created_at, updated_at=f.updated_at,
                   reviewed_at=f.reviewed_at, review_note=f.review_note)


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(None, max_length=500)

    @field_validator("note")
    @classmethod
    def _n(cls, v: str | None) -> str | None:
        return optional_text(v)


class DayMood(BaseModel):
    local_date: date
    mood: int | None


class OverviewOut(BaseModel):
    days: list[DayMood]  # last 14 local days, oldest first
    average_7d: float | None
    checkins_7d: int
    last_checkin_date: date | None
    breathing_7d: int
    messages_7d: int
    journal_shared_count: int  # entries this viewer may read
    flags: list[FlagOut]  # managing caretaker only; [] for others
    flags_visible: bool
    disclaimer: str
