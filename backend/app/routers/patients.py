"""/api/patients: patient profiles. Every route checks membership server-side."""

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, status

from app.core.deps import get_current_user, require_roles
from app.models.user import AccountType, User
from app.schemas.patients import PatientCreate, PatientListItem, PatientOut, PatientUpdate
from app.services import patient_service

router = APIRouter(prefix="/patients", tags=["patients"])


@router.get("", response_model=list[PatientListItem])
async def list_patients(user: User = Depends(get_current_user)) -> list[PatientListItem]:
    """Patients the current user has an ACTIVE membership for (any role)."""
    return await patient_service.list_patients(user)


@router.post("", response_model=PatientOut, status_code=status.HTTP_201_CREATED)
async def create_patient(
    data: PatientCreate, user: User = Depends(require_roles(AccountType.CARETAKER))
) -> PatientOut:
    """Caretakers only. The creator becomes the patient's managing caretaker."""
    return await patient_service.create_patient(user, data)


@router.get("/{patient_id}", response_model=PatientOut)
async def get_patient(patient_id: PydanticObjectId, user: User = Depends(get_current_user)) -> PatientOut:
    return await patient_service.get_patient(user, patient_id)


@router.patch("/{patient_id}", response_model=PatientOut)
async def update_patient(
    patient_id: PydanticObjectId, data: PatientUpdate, user: User = Depends(get_current_user)
) -> PatientOut:
    """Requires `manage` on this patient."""
    return await patient_service.update_patient(user, patient_id, data)
