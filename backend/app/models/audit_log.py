"""`audit_logs` collection: append-only record of important actions.

Never stores passwords, tokens or token hashes.
"""

from datetime import datetime
from typing import Any

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel

from app.core.time import utcnow


class AuditLog(Document):
    actor_id: PydanticObjectId
    action: str  # e.g. "patient.created", "invitation.accepted"
    target_type: str  # "patient" | "invitation" | "membership"
    target_id: PydanticObjectId
    patient_id: PydanticObjectId | None = None
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "audit_logs"
        indexes = [
            IndexModel([("target_id", pymongo.ASCENDING)], name="target_id"),
            IndexModel([("patient_id", pymongo.ASCENDING), ("at", pymongo.DESCENDING)], name="patient_at"),
        ]
