"""Phase 6 API: in-app alerts for caretakers and guardians (rules in app/services/alert_service.py)."""

from typing import Literal

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, Query, Response, status

from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.alerts import AlertNote, AlertOut, AlertSummary
from app.services import alert_service

router = APIRouter(prefix="/alerts", tags=["alerts"])
NO_CONTENT = status.HTTP_204_NO_CONTENT


@router.get("", response_model=list[AlertOut])
async def list_alerts(
    status_filter: Literal["active", "closed", "all"] = Query("active", alias="status"),
    patient_id: PydanticObjectId | None = None,
    limit: int = Query(100, ge=1, le=500),
    user: User = Depends(get_current_user),
) -> list[AlertOut]:
    """Alerts this user may see: `active` = open + acknowledged (default), `closed` = resolved + dismissed.
    Urgent first, then unread, then newest. Messages are reduced to the viewer's permissions."""
    return await alert_service.list_alerts(user, status_filter, patient_id, limit)


@router.get("/summary", response_model=AlertSummary)
async def summary(user: User = Depends(get_current_user)) -> AlertSummary:
    """Unread / active / urgent counts for the header badge."""
    return await alert_service.summary(user)


@router.post("/read-all")
async def read_all(user: User = Depends(get_current_user)) -> dict:
    return {"marked": await alert_service.mark_all_read(user)}


@router.post("/{alert_id}/read", status_code=NO_CONTENT)
async def mark_read(alert_id: PydanticObjectId, user: User = Depends(get_current_user)) -> Response:
    """Per user: hides the alert from this user's unread count only."""
    await alert_service.mark_read(user, alert_id)
    return Response(status_code=NO_CONTENT)


@router.post("/{alert_id}/acknowledge", status_code=NO_CONTENT)
async def acknowledge(alert_id: PydanticObjectId, user: User = Depends(get_current_user)) -> Response:
    """Caretaker: "I am handling this" (shared; the alert stays active)."""
    await alert_service.acknowledge(user, alert_id)
    return Response(status_code=NO_CONTENT)


@router.post("/{alert_id}/resolve", status_code=NO_CONTENT)
async def resolve(alert_id: PydanticObjectId, data: AlertNote, user: User = Depends(get_current_user)) -> Response:
    await alert_service.resolve(user, alert_id, data)
    return Response(status_code=NO_CONTENT)


@router.post("/{alert_id}/dismiss", status_code=NO_CONTENT)
async def dismiss(alert_id: PydanticObjectId, data: AlertNote, user: User = Depends(get_current_user)) -> Response:
    """Caretaker: not needed / false alarm. Not allowed for help requests."""
    await alert_service.dismiss(user, alert_id, data)
    return Response(status_code=NO_CONTENT)
