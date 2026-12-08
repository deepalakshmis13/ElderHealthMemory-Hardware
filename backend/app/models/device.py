"""Reminder devices (spec: `devices`) and the raw inbox of device events.

Secrets are never stored in plain text:
- `token_hash`: SHA-256 of the long random device token (issued once at claim).
- `claim_secret_hash`: SHA-256 of the secret the device got at registration; only
  the registering device can collect its token.
- `pairing_code_hash`: HMAC-SHA256 (keyed with the server secret) of the 6-digit
  code, so the 1,000,000 possible codes cannot be reversed from the database.
"""

from datetime import datetime
from enum import Enum

import pymongo
from beanie import Document, PydanticObjectId
from pydantic import BaseModel, Field
from pymongo import IndexModel

from app.core.time import utcnow


class DeviceStatus(str, Enum):
    UNPAIRED = "unpaired"  # registered, waiting for a caretaker to enter its code
    PAIRED = "paired"
    REVOKED = "revoked"


class Heartbeat(BaseModel):
    at: datetime
    battery_pct: int | None = None
    wifi_rssi: int | None = None
    storage_free_kb: int | None = None
    queue_len: int = 0
    time_valid: bool = True
    config_version: int | None = None
    firmware_version: str | None = None
    cached_recording_ids: list[str] = Field(default_factory=list)


class Device(Document):
    device_uid: str
    firmware_version: str | None = None
    label: str | None = None
    status: DeviceStatus = DeviceStatus.UNPAIRED
    patient_id: PydanticObjectId | None = None

    # registration / pairing (cleared once used)
    claim_secret_hash: str | None = None
    pairing_code_hash: str | None = None
    pairing_expires_at: datetime | None = None
    registered_at: datetime = Field(default_factory=utcnow)

    # credentials
    token_hash: str | None = None
    token_issued_at: datetime | None = None
    token_used_at: datetime | None = None  # first authenticated call; ends the claim window

    paired_by: PydanticObjectId | None = None
    paired_at: datetime | None = None
    revoked_by: PydanticObjectId | None = None
    revoked_at: datetime | None = None
    revoke_reason: str | None = None

    # status reported by the device
    last_seen_at: datetime | None = None
    last_heartbeat: Heartbeat | None = None
    applied_config_version: int | None = None
    # Last heartbeat that reported an empty event queue: everything the device
    # recorded before this moment has reached the server (used by the missed rule).
    queue_empty_at: datetime | None = None
    last_event_at: datetime | None = None
    last_config_at: datetime | None = None

    # Firebase transport bookkeeping (backend-only)
    firebase_config_version: int | None = None  # config version last published to Firebase
    firebase_doses_hash: str | None = None  # upcoming-doses list last published
    firebase_status_seen_ms: int | None = None  # last status.last_seen (server ms) processed
    firebase_cleanup_pending: bool = False  # revoked, but Firebase access not yet removed

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    class Settings:
        name = "devices"
        indexes = [
            IndexModel([("device_uid", pymongo.ASCENDING)], unique=True, name="device_uid_unique"),
            IndexModel(
                [("token_hash", pymongo.ASCENDING)], unique=True,
                partialFilterExpression={"token_hash": {"$type": "string"}}, name="token_hash_unique",
            ),
            IndexModel(
                [("pairing_code_hash", pymongo.ASCENDING)], unique=True,
                partialFilterExpression={"pairing_code_hash": {"$type": "string"}}, name="pairing_code_unique",
            ),
            # At most one paired device per patient.
            IndexModel(
                [("patient_id", pymongo.ASCENDING)], unique=True,
                partialFilterExpression={"status": "paired"}, name="one_paired_device_per_patient",
            ),
            IndexModel([("patient_id", pymongo.ASCENDING), ("status", pymongo.ASCENDING)], name="patient_status"),
        ]


class DeviceEventOutcome(str, Enum):
    APPLIED = "applied"  # changed the dose status
    RECORDED = "recorded"  # kept in history; dose status unchanged (weaker / stale / final)
    UNMATCHED = "unmatched"  # valid for this patient, but no such planned dose (e.g. old config)


class DeviceEvent(Document):
    """Every event a device uploaded, exactly once (unique per device + event_id)."""

    device_id: PydanticObjectId
    patient_id: PydanticObjectId
    event_id: str  # as generated on the device
    dose_key: str
    type: str
    occurred_at: datetime
    received_at: datetime = Field(default_factory=utcnow)
    config_version: int | None = None
    time_source: str | None = None
    outcome: DeviceEventOutcome
    detail: str | None = None
    dose_id: PydanticObjectId | None = None
    status_before: str | None = None
    status_after: str | None = None
    transport: str = "https"  # https | firebase

    class Settings:
        name = "device_events"
        indexes = [
            IndexModel([("device_id", pymongo.ASCENDING), ("event_id", pymongo.ASCENDING)],
                       unique=True, name="device_event_unique"),
            IndexModel([("patient_id", pymongo.ASCENDING), ("occurred_at", pymongo.DESCENDING)], name="patient_time"),
        ]
