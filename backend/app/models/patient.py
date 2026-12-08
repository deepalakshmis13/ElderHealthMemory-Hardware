"""`patients` collection: the person being cared for.

Who may see or change a patient is decided only by `patient_memberships`
(see app/core/permissions.py), never by fields on this document.
"""

from datetime import date, datetime

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import BaseModel, Field
from pymongo import IndexModel

from app.core.time import utcnow


class EmergencyContact(BaseModel):
    name: str
    relationship: str | None = None
    phone: str


class Patient(Document):
    full_name: str
    preferred_name: str | None = None
    date_of_birth: date
    phone: str | None = None
    address: str | None = None
    timezone: str = "Asia/Kolkata"
    language: str = "English"
    emergency_contact: EmergencyContact | None = None
    # The patient's own login account, if linked (via a "self" invitation).
    user_id: PydanticObjectId | None = None
    # Bumped when device-relevant settings change (the device polls this from Phase 4).
    config_version: int = 1
    created_by: PydanticObjectId
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "patients"
        indexes = [
            IndexModel([("created_by", pymongo.ASCENDING)], name="created_by"),
            # One login account can be linked to at most one patient profile.
            IndexModel(
                [("user_id", pymongo.ASCENDING)],
                unique=True,
                partialFilterExpression={"user_id": {"$type": "objectId"}},
                name="user_id_unique_when_set",
            ),
        ]
