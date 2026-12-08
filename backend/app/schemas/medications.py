"""Request/response models for medications and schedules."""

import re
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.medication import DoseUnit, Medication, MedicationForm, MedicationStatus, Route
from app.models.schedule import Schedule, ScheduleStatus
from app.schemas.common import optional_text, required_text

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MIN_DATE = date(2000, 1, 1)
MAX_DATE = date(2100, 12, 31)
MAX_TIMES_PER_DAY = 12
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _check_date(v: date | None, label: str) -> date | None:
    if v is not None and not (MIN_DATE <= v <= MAX_DATE):
        raise ValueError(f"{label} must be between 2000 and 2100")
    return v


def _check_amount(v: float | None) -> float | None:
    if v is None:
        return None
    if not (0 < v <= 10000):
        raise ValueError("Dose amount must be greater than 0 and at most 10000")
    if round(v, 3) != v:
        raise ValueError("Dose amount can have at most 3 decimal places")
    return v


# ---------------------------------------------------------------- medications


class _MedicationFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("name", check_fields=False)
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return None if v is None else required_text(v, "Medication name")

    @field_validator("strength", "instructions", "notes", check_fields=False)
    @classmethod
    def _opt(cls, v: str | None) -> str | None:
        return optional_text(v)

    @field_validator("dose_amount", check_fields=False)
    @classmethod
    def _amount(cls, v: float | None) -> float | None:
        return _check_amount(v)

    @field_validator("start_date", check_fields=False)
    @classmethod
    def _start(cls, v: date | None) -> date | None:
        return _check_date(v, "Start date")

    @field_validator("end_date", check_fields=False)
    @classmethod
    def _end(cls, v: date | None) -> date | None:
        return _check_date(v, "End date")


class MedicationCreate(_MedicationFields):
    name: str = Field(..., min_length=1, max_length=100)
    strength: str | None = Field(None, max_length=50)
    form: MedicationForm
    dose_amount: float
    dose_unit: DoseUnit
    route: Route
    instructions: str | None = Field(None, max_length=300)
    notes: str | None = Field(None, max_length=1000)
    start_date: date
    end_date: date | None = None

    @model_validator(mode="after")
    def _range(self) -> "MedicationCreate":
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("End date cannot be before the start date")
        return self


class MedicationUpdate(_MedicationFields):
    """Partial update; null clears optional fields (strength, instructions, notes, end_date)."""

    name: str | None = Field(None, min_length=1, max_length=100)
    strength: str | None = Field(None, max_length=50)
    form: MedicationForm | None = None
    dose_amount: float | None = None
    dose_unit: DoseUnit | None = None
    route: Route | None = None
    instructions: str | None = Field(None, max_length=300)
    notes: str | None = Field(None, max_length=1000)
    start_date: date | None = None
    end_date: date | None = None


MEDICATION_REQUIRED_FIELDS = frozenset({"name", "form", "dose_amount", "dose_unit", "route", "start_date"})


class DiscontinueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(None, max_length=300)

    @field_validator("reason")
    @classmethod
    def _reason(cls, v: str | None) -> str | None:
        return optional_text(v)


class ScheduleBrief(BaseModel):
    id: str
    times: list[str]
    days_of_week: list[int]
    start_date: date
    end_date: date | None
    status: ScheduleStatus


class MedicationOut(BaseModel):
    id: str
    patient_id: str
    name: str
    strength: str | None
    form: MedicationForm
    dose_amount: float
    dose_unit: DoseUnit
    dose_text: str
    route: Route
    instructions: str | None
    notes: str | None
    start_date: date
    end_date: date | None
    status: MedicationStatus
    discontinued_at: datetime | None
    discontinued_reason: str | None
    source: str
    created_at: datetime
    updated_at: datetime
    schedules: list[ScheduleBrief] = []

    @classmethod
    def build(cls, m: Medication, schedules: list[Schedule] | None = None) -> "MedicationOut":
        return cls(
            id=str(m.id), patient_id=str(m.patient_id), name=m.name, strength=m.strength, form=m.form,
            dose_amount=m.dose_amount, dose_unit=m.dose_unit, dose_text=m.dose_text(), route=m.route,
            instructions=m.instructions, notes=m.notes, start_date=m.start_date, end_date=m.end_date,
            status=m.status, discontinued_at=m.discontinued_at, discontinued_reason=m.discontinued_reason,
            source=m.source.value, created_at=m.created_at, updated_at=m.updated_at,
            schedules=[
                ScheduleBrief(id=str(s.id), times=s.times, days_of_week=s.days_of_week,
                              start_date=s.start_date, end_date=s.end_date, status=s.status)
                for s in (schedules or [])
            ],
        )


# ---------------------------------------------------------------- schedules


class _ScheduleFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("times", check_fields=False)
    @classmethod
    def _times(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        cleaned = [t.strip() for t in v]
        for t in cleaned:
            if not TIME_RE.match(t):
                raise ValueError(f"'{t}' is not a valid time. Use 24-hour HH:MM, e.g. 07:00 or 21:30")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("The same time is listed twice")
        if not 1 <= len(cleaned) <= MAX_TIMES_PER_DAY:
            raise ValueError(f"Choose between 1 and {MAX_TIMES_PER_DAY} times per day")
        return sorted(cleaned)

    @field_validator("days_of_week", check_fields=False)
    @classmethod
    def _days(cls, v: list[int] | None) -> list[int] | None:
        if v is None:
            return None
        if not v:
            raise ValueError("Choose at least one day of the week")
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("Days must be 0 (Monday) to 6 (Sunday)")
        if len(set(v)) != len(v):
            raise ValueError("The same day is listed twice")
        return sorted(v)

    @field_validator("start_date", check_fields=False)
    @classmethod
    def _start(cls, v: date | None) -> date | None:
        return _check_date(v, "Start date")

    @field_validator("end_date", check_fields=False)
    @classmethod
    def _end(cls, v: date | None) -> date | None:
        return _check_date(v, "End date")


class ScheduleCreate(_ScheduleFields):
    medication_id: str = Field(..., min_length=24, max_length=24)
    times: list[str]
    days_of_week: list[int]
    start_date: date
    end_date: date | None = None
    grace_minutes: int = Field(60, ge=15, le=240)

    @model_validator(mode="after")
    def _range(self) -> "ScheduleCreate":
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("End date cannot be before the start date")
        return self


class ScheduleUpdate(_ScheduleFields):
    times: list[str] | None = None
    days_of_week: list[int] | None = None
    start_date: date | None = None
    end_date: date | None = None
    grace_minutes: int | None = Field(None, ge=15, le=240)
    status: ScheduleStatus | None = None


SCHEDULE_REQUIRED_FIELDS = frozenset({"times", "days_of_week", "start_date", "grace_minutes", "status"})


class ScheduleOut(BaseModel):
    id: str
    patient_id: str
    medication_id: str
    medication_name: str
    medication_status: MedicationStatus
    times: list[str]
    days_of_week: list[int]
    days_text: str
    start_date: date
    end_date: date | None
    grace_minutes: int
    status: ScheduleStatus
    timezone: str
    voice_recording_id: str | None = None  # Phase 5
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(cls, s: Schedule, med: Medication, timezone: str) -> "ScheduleOut":
        return cls(
            id=str(s.id), patient_id=str(s.patient_id), medication_id=str(s.medication_id),
            medication_name=med.name, medication_status=med.status, times=s.times,
            days_of_week=s.days_of_week, days_text=days_text(s.days_of_week),
            start_date=s.start_date, end_date=s.end_date, grace_minutes=s.grace_minutes,
            status=s.status, timezone=timezone,
            voice_recording_id=str(s.voice_recording_id) if s.voice_recording_id else None,
            created_at=s.created_at, updated_at=s.updated_at,
        )


def days_text(days: list[int]) -> str:
    if len(days) == 7:
        return "Every day"
    if days == [0, 1, 2, 3, 4]:
        return "Weekdays"
    if days == [5, 6]:
        return "Weekends"
    return ", ".join(DAY_NAMES[d] for d in days)
