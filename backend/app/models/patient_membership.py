"""`patient_memberships` collection: who can see / do what for each patient.

Every patient-scoped API call is authorised against this collection (see
app/core/permissions.py). Memberships are created when a caretaker creates a
patient (caretaker + manage) and when an invitation is accepted (guardian / self).
"""

from datetime import datetime
from enum import Enum

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import BaseModel, Field
from pymongo import IndexModel

from app.core.time import utcnow


class MembershipRole(str, Enum):
    CARETAKER = "caretaker"
    GUARDIAN = "guardian"
    SELF = "self"  # the patient's own account


class MembershipStatus(str, Enum):
    INVITED = "invited"
    ACTIVE = "active"
    REVOKED = "revoked"


class Permission(str, Enum):
    VIEW_MEDICATIONS = "view_medications"
    VIEW_ADHERENCE = "view_adherence"
    VIEW_MOOD = "view_mood"
    VIEW_JOURNAL = "view_journal"
    RECORD_VOICE = "record_voice"
    RECEIVE_ALERTS = "receive_alerts"
    MANAGE = "manage"


class Permissions(BaseModel):
    view_medications: bool = False
    view_adherence: bool = False
    view_mood: bool = False
    view_journal: bool = False
    record_voice: bool = False
    receive_alerts: bool = False
    manage: bool = False


class PatientMembership(Document):
    patient_id: PydanticObjectId
    user_id: PydanticObjectId
    role: MembershipRole
    relationship: str | None = None  # e.g. "son"
    permissions: Permissions = Field(default_factory=Permissions)
    status: MembershipStatus = MembershipStatus.INVITED
    invitation_id: PydanticObjectId | None = None  # the invitation that created it, if any
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "patient_memberships"
        indexes = [
            IndexModel(
                [("patient_id", pymongo.ASCENDING), ("user_id", pymongo.ASCENDING)],
                unique=True,
                name="patient_user_unique",
            ),
            IndexModel([("user_id", pymongo.ASCENDING), ("status", pymongo.ASCENDING)], name="user_status"),
        ]
