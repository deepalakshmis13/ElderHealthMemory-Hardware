"""`auth_sessions` collection: one row per issued refresh token.

Only a SHA-256 hash of the refresh token is stored. Sessions are rotated on
every refresh and revoked on logout; if a revoked token is presented again
(token theft / replay), every session of that user is revoked.
"""

from datetime import datetime

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import Field
from pymongo import IndexModel

from app.core.time import utcnow


class AuthSession(Document):
    user_id: PydanticObjectId
    token_hash: str
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime
    revoked_at: datetime | None = None
    replaced_by: PydanticObjectId | None = None
    user_agent: str | None = None

    class Settings:
        name = "auth_sessions"
        indexes = [
            IndexModel([("token_hash", pymongo.ASCENDING)], unique=True, name="token_hash_unique"),
            IndexModel([("user_id", pymongo.ASCENDING)], name="user_id"),
            # MongoDB deletes expired sessions automatically
            IndexModel([("expires_at", pymongo.ASCENDING)], expireAfterSeconds=0, name="expires_ttl"),
        ]
