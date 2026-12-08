"""`users` collection: every person who can log in."""

from datetime import datetime
from enum import Enum

import pymongo
from beanie import Document
from pydantic import EmailStr, Field
from pymongo import IndexModel

from app.core.time import utcnow


class AccountType(str, Enum):
    CARETAKER = "caretaker"
    GUARDIAN = "guardian"
    PATIENT = "patient"


class User(Document):
    name: str
    email: EmailStr  # stored lower-cased
    phone: str | None = None
    password_hash: str  # Argon2id hash, never the plain password
    account_type: AccountType
    is_active: bool = True
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    last_login_at: datetime | None = None

    class Settings:
        name = "users"
        indexes = [IndexModel([("email", pymongo.ASCENDING)], unique=True, name="email_unique")]
