"""Phase 3 API: medications, schedules, doses and in-app alerts.

Every record is addressed under its patient (/patients/{patient_id}/...), and the
service layer checks both the caller's membership for that patient AND that the
record belongs to that patient, so ids from another patient return 404.
"""

from datetime import date

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, Query, Response, status

from app.core.deps import get_current_user
from app.models.medication import MedicationStatus
from app.models.user import User
from app.schemas.doses import DoseListOut, DoseOut, EventCreate, EventOut, EventResult
from app.schemas.medications import (
    DiscontinueRequest,
    MedicationCreate,
    MedicationOut,
    MedicationUpdate,
    ScheduleCreate,
    ScheduleOut,
    ScheduleUpdate,
)
from app.services import dose_service, medication_service

patient_meds = APIRouter(prefix="/patients/{patient_id}", tags=["medications"])


# ---------------------------------------------------------------- medications

@patient_meds.get("/medications", response_model=list[MedicationOut])
async def list_medications(
    patient_id: PydanticObjectId,
    status_filter: MedicationStatus | None = Query(None, alias="status"),
    user: User = Depends(get_current_user),
) -> list[MedicationOut]:
    """Requires `view_medications`."""
    return await medication_service.list_medications(user, patient_id, status_filter)


@patient_meds.post("/medications", response_model=MedicationOut, status_code=status.HTTP_201_CREATED)
async def create_medication(
    patient_id: PydanticObjectId, data: MedicationCreate, user: User = Depends(get_current_user)
) -> MedicationOut:
    """Requires `manage`."""
    return await medication_service.create_medication(user, patient_id, data)


@patient_meds.get("/medications/{medication_id}", response_model=MedicationOut)
async def get_medication(
    patient_id: PydanticObjectId, medication_id: PydanticObjectId, user: User = Depends(get_current_user)
) -> MedicationOut:
    return await medication_service.get_medication(user, patient_id, medication_id)


@patient_meds.patch("/medications/{medication_id}", response_model=MedicationOut)
async def update_medication(
    patient_id: PydanticObjectId, medication_id: PydanticObjectId, data: MedicationUpdate,
    user: User = Depends(get_current_user),
) -> MedicationOut:
    return await medication_service.update_medication(user, patient_id, medication_id, data)


@patient_meds.post("/medications/{medication_id}/discontinue", response_model=MedicationOut)
async def discontinue_medication(
    patient_id: PydanticObjectId, medication_id: PydanticObjectId, data: DiscontinueRequest,
    user: User = Depends(get_current_user),
) -> MedicationOut:
    """Never deletes: the medication and its dose history are kept."""
    return await medication_service.discontinue_medication(user, patient_id, medication_id, data)


# ---------------------------------------------------------------- schedules

@patient_meds.get("/schedules", response_model=list[ScheduleOut])
async def list_schedules(
    patient_id: PydanticObjectId,
    medication_id: PydanticObjectId | None = None,
    user: User = Depends(get_current_user),
) -> list[ScheduleOut]:
    return await medication_service.list_schedules(user, patient_id, medication_id)


@patient_meds.post("/schedules", response_model=ScheduleOut, status_code=status.HTTP_201_CREATED)
async def create_schedule(
    patient_id: PydanticObjectId, data: ScheduleCreate, user: User = Depends(get_current_user)
) -> ScheduleOut:
    return await medication_service.create_schedule(user, patient_id, data)


@patient_meds.patch("/schedules/{schedule_id}", response_model=ScheduleOut)
async def update_schedule(
    patient_id: PydanticObjectId, schedule_id: PydanticObjectId, data: ScheduleUpdate,
    user: User = Depends(get_current_user),
) -> ScheduleOut:
    """Edit, pause (status=paused) or resume (status=active)."""
    return await medication_service.update_schedule(user, patient_id, schedule_id, data)


# ---------------------------------------------------------------- doses

@patient_meds.get("/doses", response_model=DoseListOut)
async def list_doses(
    patient_id: PydanticObjectId,
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to"),
    user: User = Depends(get_current_user),
) -> DoseListOut:
    """Requires `view_adherence`. Dates are the patient's local dates; default: today."""
    return await dose_service.list_doses(user, patient_id, date_from, date_to)


@patient_meds.get("/doses/upcoming", response_model=list[DoseOut])
async def upcoming_doses(
    patient_id: PydanticObjectId, limit: int = Query(10, ge=1, le=50), user: User = Depends(get_current_user)
) -> list[DoseOut]:
    return await dose_service.upcoming_doses(user, patient_id, limit)


@patient_meds.get("/doses/{dose_id}/events", response_model=list[EventOut])
async def list_events(
    patient_id: PydanticObjectId, dose_id: PydanticObjectId, user: User = Depends(get_current_user)
) -> list[EventOut]:
    return await dose_service.list_events(user, patient_id, dose_id)


@patient_meds.post("/doses/{dose_id}/events", response_model=EventResult, status_code=status.HTTP_201_CREATED)
async def record_event(
    patient_id: PydanticObjectId, dose_id: PydanticObjectId, data: EventCreate, response: Response,
    user: User = Depends(get_current_user),
) -> EventResult:
    """taken / skipped: managing caretaker (caregiver-reported) or the patient (self-reported).
    acknowledged / snoozed: the patient only. Acknowledged never means taken."""
    result = await dose_service.record_event(user, patient_id, dose_id, data)
    if result.duplicate:
        response.status_code = status.HTTP_200_OK
    return result
