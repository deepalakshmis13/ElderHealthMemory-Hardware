"""Phase 7: `prescriptions` and `prescription_extractions`.

- A Prescription is an uploaded image (kept privately, never served publicly).
- A PrescriptionExtraction is ONE caretaker-selected crop of that image plus the CRNN's
  medicine-name SUGGESTION. It is a draft: nothing becomes a medication until the
  caretaker reviews every field and explicitly confirms (status -> confirmed, with the
  id of the medication that was created). Discarded drafts are kept for the audit trail.
"""

from datetime import datetime
from enum import Enum

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import BaseModel, Field
from pymongo import IndexModel

from app.core.time import utcnow


class PrescriptionStatus(str, Enum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class Prescription(Document):
    patient_id: PydanticObjectId
    uploaded_by: PydanticObjectId
    original_filename: str | None = None  # sanitised; display only
    content_type: str  # detected from the file content, not the client's claim
    size_bytes: int
    sha256: str
    width: int  # after applying the camera's EXIF orientation (what the browser shows)
    height: int
    storage_key: str
    # How many medicines the caretaker counts on this prescription (caretaker-entered).
    expected_medicine_count: int | None = None
    status: PrescriptionStatus = PrescriptionStatus.ACTIVE
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "prescriptions"
        indexes = [
            IndexModel([("patient_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)], name="patient_created"),
        ]


class ExtractionStatus(str, Enum):
    PENDING = "pending"  # suggestion shown, waiting for the caretaker
    CONFIRMING = "confirming"  # short-lived lock while the medication is being created
    CONFIRMED = "confirmed"
    DISCARDED = "discarded"


class CropBox(BaseModel):
    x: int
    y: int
    width: int
    height: int


class PrescriptionExtraction(Document):
    patient_id: PydanticObjectId
    prescription_id: PydanticObjectId
    crop: CropBox
    # Model output: a suggestion, never saved as a medication by itself.
    predicted_text: str
    confidence: float  # lowest per-character confidence, 0..1
    mean_confidence: float
    low_confidence: bool
    model_file: str
    model_sha256: str
    status: ExtractionStatus = ExtractionStatus.PENDING
    created_by: PydanticObjectId
    created_at: datetime = Field(default_factory=utcnow)
    # Filled on confirmation (all values typed or checked by the caretaker)
    confirmed_name: str | None = None
    name_corrected: bool | None = None  # caretaker changed the suggested name
    total_doses: int | None = None  # "number of doses" if written on the prescription
    medication_id: PydanticObjectId | None = None
    schedule_id: PydanticObjectId | None = None
    confirmed_by: PydanticObjectId | None = None
    confirmed_at: datetime | None = None
    discarded_by: PydanticObjectId | None = None
    discarded_at: datetime | None = None

    class Settings:
        name = "prescription_extractions"
        indexes = [
            IndexModel([("prescription_id", pymongo.ASCENDING), ("created_at", pymongo.ASCENDING)], name="rx_created"),
            IndexModel([("patient_id", pymongo.ASCENDING), ("status", pymongo.ASCENDING)], name="patient_status"),
        ]
