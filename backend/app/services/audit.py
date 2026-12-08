"""Write entries to `audit_logs`. Callers must never pass tokens or secrets."""

import logging
from typing import Any

from beanie import PydanticObjectId

from app.models.audit_log import AuditLog

logger = logging.getLogger(__name__)

_FORBIDDEN_KEYS = {"token", "token_hash", "password", "password_hash", "invite_token"}


def _clean(data: dict[str, Any] | None) -> dict[str, Any] | None:
    if data is None:
        return None
    return {k: v for k, v in data.items() if k not in _FORBIDDEN_KEYS}


async def record(
    *,
    actor_id: PydanticObjectId,
    action: str,
    target_type: str,
    target_id: PydanticObjectId,
    patient_id: PydanticObjectId | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    await AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        patient_id=patient_id,
        before=_clean(before),
        after=_clean(after),
    ).insert()
    logger.info("audit action=%s actor=%s target=%s:%s", action, actor_id, target_type, target_id)
