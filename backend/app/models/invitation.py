"""`invitations` collection: a caretaker's offer to join a patient's care team.

- The invitation is bound to one existing account (`invitee_user_id`) when it is
  created; only that account can accept it.
- The secret token is shown once to the caretaker (as a link) and only its
  SHA-256 hash is stored.
- Single use: acceptance atomically moves status from `pending` to `accepted`.
"""

from datetime import datetime
from enum import Enum

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import EmailStr, Field
from pymongo import IndexModel

from app.core.time import utcnow
from app.models.patient_membership import Permissions


class InvitationRole(str, Enum):
    GUARDIAN = "guardian"
    SELF = "self"  # links the patient's own login account to the profile


class InvitationStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    REVOKED = "revoked"
    EXPIRED = "expired"


class Invitation(Document):
    patient_id: PydanticObjectId
    email: EmailStr
    invitee_user_id: PydanticObjectId
    role: InvitationRole
    relationship: str | None = None
    permissions: Permissions = Field(default_factory=Permissions)
    token_hash: str
    status: InvitationStatus = InvitationStatus.PENDING
    expires_at: datetime
    accepted_at: datetime | None = None
    responded_at: datetime | None = None
    created_by: PydanticObjectId
    created_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "invitations"
        indexes = [
            IndexModel([("token_hash", pymongo.ASCENDING)], unique=True, name="token_hash_unique"),
            IndexModel([("patient_id", pymongo.ASCENDING), ("created_at", pymongo.DESCENDING)], name="patient_created"),
            IndexModel([("invitee_user_id", pymongo.ASCENDING), ("status", pymongo.ASCENDING)], name="invitee_status"),
            # At most one pending invitation per patient + account.
            IndexModel(
                [("patient_id", pymongo.ASCENDING), ("invitee_user_id", pymongo.ASCENDING)],
                unique=True,
                partialFilterExpression={"status": "pending"},
                name="one_pending_per_invitee",
            ),
        ]
