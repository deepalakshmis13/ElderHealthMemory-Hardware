"""Phase 7 API: prescription images, OCR medicine-name suggestions, caretaker confirmation.

All endpoints require the managing caretaker (`manage`) for the patient. A medication is
created only by POST .../confirm, never by the OCR step.
"""

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, File, Response, UploadFile, status

from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.prescriptions import (
    ConfirmRequest,
    ConfirmResult,
    CropRequest,
    ExtractionOut,
    PrescriptionOut,
    PrescriptionUpdate,
)
from app.services import prescription_service

router = APIRouter(prefix="/patients/{patient_id}/prescriptions", tags=["prescriptions"])


@router.post("", response_model=PrescriptionOut, status_code=status.HTTP_201_CREATED)
async def upload_prescription(
    patient_id: PydanticObjectId, file: UploadFile = File(...), user: User = Depends(get_current_user)
) -> PrescriptionOut:
    """Multipart upload of one JPEG/PNG/WebP image (size limit: PRESCRIPTION_MAX_MB)."""
    return await prescription_service.upload(user, patient_id, file)


@router.get("", response_model=list[PrescriptionOut])
async def list_prescriptions(patient_id: PydanticObjectId, user: User = Depends(get_current_user)
                             ) -> list[PrescriptionOut]:
    return await prescription_service.list_prescriptions(user, patient_id)


@router.get("/{prescription_id}", response_model=PrescriptionOut)
async def get_prescription(patient_id: PydanticObjectId, prescription_id: PydanticObjectId,
                           user: User = Depends(get_current_user)) -> PrescriptionOut:
    return await prescription_service.get_prescription(user, patient_id, prescription_id)


@router.patch("/{prescription_id}", response_model=PrescriptionOut)
async def update_prescription(patient_id: PydanticObjectId, prescription_id: PydanticObjectId,
                              data: PrescriptionUpdate, user: User = Depends(get_current_user)) -> PrescriptionOut:
    """Set the caretaker-counted number of medicines, or archive / re-open."""
    return await prescription_service.update_prescription(user, patient_id, prescription_id, data)


@router.get("/{prescription_id}/image")
async def prescription_image(patient_id: PydanticObjectId, prescription_id: PydanticObjectId,
                             user: User = Depends(get_current_user)) -> Response:
    data, content_type = await prescription_service.image(user, patient_id, prescription_id)
    return Response(content=data, media_type=content_type, headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline",
    })


@router.post("/{prescription_id}/extractions", response_model=ExtractionOut, status_code=status.HTTP_201_CREATED)
async def extract(patient_id: PydanticObjectId, prescription_id: PydanticObjectId, crop: CropRequest,
                  user: User = Depends(get_current_user)) -> ExtractionOut:
    """Read ONE selected medicine-name line. Returns a suggestion only; nothing is saved as a medication."""
    return await prescription_service.extract(user, patient_id, prescription_id, crop)


@router.post("/{prescription_id}/extractions/{extraction_id}/discard", response_model=ExtractionOut)
async def discard(patient_id: PydanticObjectId, prescription_id: PydanticObjectId,
                  extraction_id: PydanticObjectId, user: User = Depends(get_current_user)) -> ExtractionOut:
    return await prescription_service.discard(user, patient_id, prescription_id, extraction_id)


@router.post("/{prescription_id}/extractions/{extraction_id}/confirm", response_model=ConfirmResult,
             status_code=status.HTTP_201_CREATED)
async def confirm(patient_id: PydanticObjectId, prescription_id: PydanticObjectId,
                  extraction_id: PydanticObjectId, data: ConfirmRequest,
                  user: User = Depends(get_current_user)) -> ConfirmResult:
    """Create the medication and its schedule from caretaker-entered, caretaker-confirmed values."""
    return await prescription_service.confirm(user, patient_id, prescription_id, extraction_id, data)
