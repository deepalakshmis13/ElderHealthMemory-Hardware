"""Request/response models for Phase 7 (prescription upload, OCR suggestions, confirmation)."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.prescription import ExtractionStatus, Prescription, PrescriptionExtraction, PrescriptionStatus
from app.schemas.medications import MedicationCreate, MedicationOut, ScheduleOut, _ScheduleFields

# Suggestions whose weakest character is below this are flagged "low confidence" and the
# UI does not pre-fill them. Chosen from the validation split (ml/MODEL_REPORT.md): even
# above it, only about 65% of suggestions were exactly right, so every suggestion is
# shown as unverified.
LOW_CONFIDENCE_THRESHOLD = 0.8


class PrescriptionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_medicine_count: int | None = Field(None, ge=1, le=30)
    status: PrescriptionStatus | None = None


class CropRequest(BaseModel):
    """Rectangle in pixels of the image as displayed (camera orientation applied)."""

    model_config = ConfigDict(extra="forbid")

    x: int = Field(..., ge=0)
    y: int = Field(..., ge=0)
    width: int = Field(..., ge=8, le=20000)
    height: int = Field(..., ge=8, le=20000)


class ExtractionOut(BaseModel):
    id: str
    prescription_id: str
    crop: CropRequest
    suggested_name: str
    confidence: float
    mean_confidence: float
    low_confidence: bool
    status: ExtractionStatus
    created_at: datetime
    confirmed_name: str | None
    name_corrected: bool | None
    total_doses: int | None
    medication_id: str | None
    confirmed_at: datetime | None
    notice: str = (
        "This is a computer suggestion from handwriting recognition. It is often wrong. "
        "Check it against the prescription and correct it before saving."
    )

    @classmethod
    def build(cls, e: PrescriptionExtraction) -> "ExtractionOut":
        return cls(
            id=str(e.id), prescription_id=str(e.prescription_id), crop=CropRequest(**e.crop.model_dump()),
            suggested_name=e.predicted_text, confidence=e.confidence, mean_confidence=e.mean_confidence,
            low_confidence=e.low_confidence, status=e.status, created_at=e.created_at,
            confirmed_name=e.confirmed_name, name_corrected=e.name_corrected, total_doses=e.total_doses,
            medication_id=str(e.medication_id) if e.medication_id else None, confirmed_at=e.confirmed_at,
        )


class PrescriptionOut(BaseModel):
    id: str
    patient_id: str
    original_filename: str | None
    content_type: str
    size_bytes: int
    width: int
    height: int
    expected_medicine_count: int | None
    confirmed_count: int
    status: PrescriptionStatus
    created_at: datetime
    extractions: list[ExtractionOut] = []

    @classmethod
    def build(cls, p: Prescription, extractions: list[PrescriptionExtraction]) -> "PrescriptionOut":
        return cls(
            id=str(p.id), patient_id=str(p.patient_id), original_filename=p.original_filename,
            content_type=p.content_type, size_bytes=p.size_bytes, width=p.width, height=p.height,
            expected_medicine_count=p.expected_medicine_count,
            confirmed_count=sum(1 for e in extractions if e.status == ExtractionStatus.CONFIRMED),
            status=p.status, created_at=p.created_at,
            extractions=[ExtractionOut.build(e) for e in extractions],
        )


class ConfirmSchedule(_ScheduleFields):
    """How often the medicine is taken (caretaker-entered). Dates default to the medication's."""

    times: list[str]
    days_of_week: list[int]
    start_date: date | None = None
    end_date: date | None = None
    grace_minutes: int = Field(60, ge=15, le=240)


class Confirmations(BaseModel):
    """The caretaker must tick every item: each says 'I checked this against the prescription'."""

    model_config = ConfigDict(extra="forbid")

    name: Literal[True]
    strength: Literal[True]
    form: Literal[True]
    dose: Literal[True]  # amount per dose + unit
    frequency: Literal[True]  # times per day + days
    instructions: Literal[True]
    dates: Literal[True]  # start / end dates
    total_doses: Literal[True]


class ConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    medication: MedicationCreate
    schedule: ConfirmSchedule
    total_doses: int | None = Field(None, ge=1, le=10000)  # only if written on the prescription
    confirmations: Confirmations

    @model_validator(mode="after")
    def _dates(self) -> "ConfirmRequest":
        start = self.schedule.start_date or self.medication.start_date
        end = self.schedule.end_date if self.schedule.end_date is not None else self.medication.end_date
        if end is not None and end < start:
            raise ValueError("The schedule end date cannot be before its start date")
        return self


class ConfirmResult(BaseModel):
    extraction: ExtractionOut
    medication: MedicationOut
    schedule: ScheduleOut
