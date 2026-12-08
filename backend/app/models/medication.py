"""`medications` collection: medicines entered by a caretaker for one patient.

Medications are never deleted: discontinuing keeps the record (and all dose
history that refers to it). Nothing here is inferred or recommended by the app;
every value is entered by a caretaker.
"""

from datetime import date, datetime
from enum import Enum

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel

from app.core.time import utcnow


class MedicationForm(str, Enum):
    TABLET = "tablet"
    CAPSULE = "capsule"
    LIQUID = "liquid"
    INJECTION = "injection"
    INHALER = "inhaler"
    DROPS = "drops"
    CREAM = "cream"
    PATCH = "patch"
    POWDER = "powder"
    OTHER = "other"


class DoseUnit(str, Enum):
    TABLET = "tablet"
    CAPSULE = "capsule"
    ML = "ml"
    MG = "mg"
    MCG = "mcg"
    G = "g"
    DROP = "drop"
    PUFF = "puff"
    UNIT = "unit"
    SACHET = "sachet"
    PATCH = "patch"
    APPLICATION = "application"


class Route(str, Enum):
    ORAL = "oral"
    SUBLINGUAL = "sublingual"
    TOPICAL = "topical"
    INHALED = "inhaled"
    NASAL = "nasal"
    EYE = "eye"
    EAR = "ear"
    INJECTION = "injection"
    TRANSDERMAL = "transdermal"
    RECTAL = "rectal"
    OTHER = "other"


class MedicationStatus(str, Enum):
    ACTIVE = "active"
    DISCONTINUED = "discontinued"


class MedicationSource(str, Enum):
    MANUAL = "manual"
    PRESCRIPTION = "prescription"  # Phase 7 (OCR, caretaker-verified)


class Medication(Document):
    patient_id: PydanticObjectId
    name: str
    strength: str | None = None  # as written on the prescription, e.g. "500 mg"
    form: MedicationForm
    dose_amount: float  # how much per dose, e.g. 1 (tablet), 5 (ml)
    dose_unit: DoseUnit
    route: Route
    instructions: str | None = None  # dosage instructions, e.g. "After breakfast"
    notes: str | None = None
    start_date: date
    end_date: date | None = None
    status: MedicationStatus = MedicationStatus.ACTIVE
    discontinued_at: datetime | None = None
    discontinued_by: PydanticObjectId | None = None
    discontinued_reason: str | None = None
    source: MedicationSource = MedicationSource.MANUAL
    created_by: PydanticObjectId
    updated_by: PydanticObjectId
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "medications"
        indexes = [
            IndexModel([("patient_id", pymongo.ASCENDING), ("status", pymongo.ASCENDING)], name="patient_status"),
        ]

    def dose_text(self) -> str:
        amount = f"{self.dose_amount:g}"
        unit = self.dose_unit.value
        plural = "" if self.dose_amount == 1 or unit in {"ml", "mg", "mcg", "g"} else "s"
        return f"{amount} {unit}{plural}"
