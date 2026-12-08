"""Device authentication for /api/device/v1 (separate from user login).

The device sends `Authorization: Bearer <device token>`. Only the SHA-256 of the
token is stored. A user JWT is never accepted here (it is not a stored device
token hash), and a device token is never accepted by the user API (it is not a
valid JWT). Revoking a device deletes its token hash, so the token stops working
immediately.
"""

import logging

from fastapi import Depends, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.errors import AppError
from app.core.security import hash_token
from app.core.time import utcnow
from app.models.device import Device, DeviceStatus

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False)
DEVICE_TOKEN_PREFIX = "ehmd_"


def _unauthenticated() -> AppError:
    return AppError(status.HTTP_401_UNAUTHORIZED, "invalid_device_token",
                    "Device is not paired or its token was revoked. Pair the device again.",
                    {"WWW-Authenticate": "Bearer"})


async def get_current_device(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Device:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthenticated()
    token = credentials.credentials
    if not token.startswith(DEVICE_TOKEN_PREFIX) or len(token) > 200:
        raise _unauthenticated()
    device = await Device.find_one(Device.token_hash == hash_token(token), Device.status == DeviceStatus.PAIRED)
    if device is None or device.patient_id is None:
        raise _unauthenticated()

    now = utcnow()
    update: dict = {"last_seen_at": now}
    if device.token_used_at is None:
        # First authenticated call: the device has its token, so the claim window closes.
        update.update({"token_used_at": now, "claim_secret_hash": None})
    await Device.get_pymongo_collection().update_one({"_id": device.id}, {"$set": update})
    device.last_seen_at = now
    return device
