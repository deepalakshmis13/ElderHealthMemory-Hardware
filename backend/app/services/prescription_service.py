"""Phase 7: prescription images, CRNN medicine-name suggestions and caretaker confirmation.

Safety rules (enforced here, on the server):
- Only the managing caretaker (`manage`) can upload, view, read or confirm prescriptions.
- The CRNN reads ONE caretaker-selected crop and returns a medicine-name SUGGESTION.
  It never produces dosage, frequency, quantity or dates; those are always typed by the
  caretaker.
- A suggestion is stored only as a draft extraction. A medication is created only by the
  confirm call, which requires every field and every confirmation checkbox, and goes
  through the normal medication service (same validation, duplicate check and audit log).
- Images are stored privately and returned only through this permission check.
"""

import hashlib
import io
import logging
import re

from beanie import PydanticObjectId
from fastapi import UploadFile, status
from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.core.errors import AppError
from app.core.permissions import require_patient_permission
from app.core.time import utcnow
from app.models.medication import Medication, MedicationSource
from app.models.patient_membership import Permission
from app.models.prescription import (
    CropBox,
    ExtractionStatus,
    Prescription,
    PrescriptionExtraction,
    PrescriptionStatus,
)
from app.models.user import User
from app.schemas.medications import ScheduleCreate
from app.schemas.prescriptions import (
    LOW_CONFIDENCE_THRESHOLD,
    ConfirmRequest,
    ConfirmResult,
    CropRequest,
    ExtractionOut,
    PrescriptionOut,
    PrescriptionUpdate,
)
from app.services import audit, medication_service, storage

logger = logging.getLogger(__name__)

ALLOWED_FORMATS = {"JPEG": ("image/jpeg", "jpg"), "PNG": ("image/png", "png"), "WEBP": ("image/webp", "webp")}
MAX_PIXELS = 40_000_000  # e.g. 8000 x 5000; larger images are refused (decompression bombs)
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
MAX_PER_PATIENT_LIST = 100


def _err(code: int, error: str, message: str) -> AppError:
    return AppError(code, error, message)


def _validation(message: str) -> AppError:
    return _err(status.HTTP_422_UNPROCESSABLE_CONTENT, "validation_error", message)


def _safe_filename(name: str | None) -> str | None:
    if not name:
        return None
    base = re.split(r"[\\/]", name)[-1]
    base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip()
    return base[:100] or None


def _open_oriented(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)  # same orientation the browser displays
    return img


async def _get_rx(patient_id: PydanticObjectId, prescription_id: PydanticObjectId) -> Prescription:
    rx = await Prescription.get(prescription_id)
    if rx is None or rx.patient_id != patient_id:  # never reveal other patients' records
        raise _err(status.HTTP_404_NOT_FOUND, "prescription_not_found", "Prescription not found.")
    return rx


async def _get_extraction(rx: Prescription, extraction_id: PydanticObjectId) -> PrescriptionExtraction:
    e = await PrescriptionExtraction.get(extraction_id)
    if e is None or e.prescription_id != rx.id or e.patient_id != rx.patient_id:
        raise _err(status.HTTP_404_NOT_FOUND, "extraction_not_found", "Suggestion not found.")
    return e


async def _extractions(rx: Prescription) -> list[PrescriptionExtraction]:
    return await PrescriptionExtraction.find(
        PrescriptionExtraction.prescription_id == rx.id
    ).sort("+created_at").to_list()


# ---------------------------------------------------------------- prescriptions


async def upload(user: User, patient_id: PydanticObjectId, file: UploadFile) -> PrescriptionOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    limit = get_settings().prescription_max_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if not data:
        raise _validation("The file is empty. Choose a photo or scan of the prescription.")
    if len(data) > limit:
        raise _err(status.HTTP_413_CONTENT_TOO_LARGE, "file_too_large",
                   f"The image is larger than {get_settings().prescription_max_mb} MB. Use a smaller photo.")
    try:
        probe = Image.open(io.BytesIO(data))
        fmt = probe.format
        probe.verify()  # detects truncated / corrupt files
        img = _open_oriented(data)
        img.load()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, ValueError) as exc:
        raise _validation("This file is not a readable image. Upload a JPEG, PNG or WebP photo.") from exc
    if fmt not in ALLOWED_FORMATS:
        raise _validation("Upload a JPEG, PNG or WebP image.")
    width, height = img.size
    if width * height > MAX_PIXELS:
        raise _validation("The image has too many pixels. Use a smaller photo.")
    if width < 32 or height < 32:
        raise _validation("The image is too small to read.")
    content_type, ext = ALLOWED_FORMATS[fmt]

    rx_id = PydanticObjectId()
    key = f"patients/{patient_id}/prescriptions/{rx_id}/original.{ext}"
    storage.save_bytes(key, data)
    rx = Prescription(
        id=rx_id, patient_id=patient_id, uploaded_by=user.id,  # type: ignore[arg-type]
        original_filename=_safe_filename(file.filename), content_type=content_type, size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(), width=width, height=height, storage_key=key,
    )
    await rx.insert()
    await audit.record(actor_id=user.id, action="prescription.uploaded", target_type="prescription",  # type: ignore[arg-type]
                       target_id=rx.id, patient_id=patient_id,  # type: ignore[arg-type]
                       after={"size_bytes": rx.size_bytes, "content_type": content_type, "sha256": rx.sha256})
    return PrescriptionOut.build(rx, [])


async def list_prescriptions(user: User, patient_id: PydanticObjectId) -> list[PrescriptionOut]:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    rxs = await Prescription.find(Prescription.patient_id == patient_id).sort("-created_at").limit(
        MAX_PER_PATIENT_LIST).to_list()
    ex = await PrescriptionExtraction.find(
        PrescriptionExtraction.patient_id == patient_id
    ).sort("+created_at").to_list()
    by_rx: dict = {}
    for e in ex:
        by_rx.setdefault(e.prescription_id, []).append(e)
    return [PrescriptionOut.build(r, by_rx.get(r.id, [])) for r in rxs]


async def get_prescription(user: User, patient_id: PydanticObjectId, prescription_id: PydanticObjectId
                           ) -> PrescriptionOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    rx = await _get_rx(patient_id, prescription_id)
    return PrescriptionOut.build(rx, await _extractions(rx))


async def image(user: User, patient_id: PydanticObjectId, prescription_id: PydanticObjectId
                ) -> tuple[bytes, str]:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    rx = await _get_rx(patient_id, prescription_id)
    try:
        return storage.read_bytes(rx.storage_key), rx.content_type
    except FileNotFoundError as exc:
        raise _err(status.HTTP_404_NOT_FOUND, "image_missing", "The stored image file is missing.") from exc


async def update_prescription(user: User, patient_id: PydanticObjectId, prescription_id: PydanticObjectId,
                              data: PrescriptionUpdate) -> PrescriptionOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    rx = await _get_rx(patient_id, prescription_id)
    changes = data.model_dump(exclude_unset=True)
    if "status" in changes and changes["status"] is None:
        raise _validation("Status cannot be empty")
    before = {k: getattr(rx, k) for k in changes}
    for k, v in changes.items():
        setattr(rx, k, v)
    rx.updated_at = utcnow()
    await rx.save()
    await audit.record(actor_id=user.id, action="prescription.updated", target_type="prescription",  # type: ignore[arg-type]
                       target_id=rx.id, patient_id=patient_id,  # type: ignore[arg-type]
                       before={k: getattr(v, "value", v) for k, v in before.items()},
                       after={k: getattr(v, "value", v) for k, v in changes.items()})
    return PrescriptionOut.build(rx, await _extractions(rx))


# ---------------------------------------------------------------- OCR suggestion


def _recognize(data: bytes, crop: CropRequest):  # noqa: ANN202 - runs in a worker thread
    from app.ocr.crnn import get_model

    img = _open_oriented(data)
    region = img.crop((crop.x, crop.y, crop.x + crop.width, crop.y + crop.height))
    model = get_model()
    return model.recognize(region), model.meta


async def extract(user: User, patient_id: PydanticObjectId, prescription_id: PydanticObjectId,
                  crop: CropRequest) -> ExtractionOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    rx = await _get_rx(patient_id, prescription_id)
    if rx.status != PrescriptionStatus.ACTIVE:
        raise _err(status.HTTP_409_CONFLICT, "prescription_archived", "This prescription is archived.")
    if crop.x + crop.width > rx.width or crop.y + crop.height > rx.height:
        raise _validation("The selected area is outside the image. Select the area again.")
    try:
        data = storage.read_bytes(rx.storage_key)
    except FileNotFoundError as exc:
        raise _err(status.HTTP_404_NOT_FOUND, "image_missing", "The stored image file is missing.") from exc
    try:
        rec, meta = await run_in_threadpool(_recognize, data, crop)
    except FileNotFoundError as exc:
        logger.error("OCR model files missing: %s", exc)
        raise _err(status.HTTP_503_SERVICE_UNAVAILABLE, "ocr_unavailable",
                   "Handwriting recognition is not available on this server. Enter the medicine by hand.") from exc
    e = PrescriptionExtraction(
        patient_id=patient_id, prescription_id=rx.id,  # type: ignore[arg-type]
        crop=CropBox(**crop.model_dump()), predicted_text=rec.text, confidence=rec.confidence,
        mean_confidence=rec.mean_confidence,
        low_confidence=(not rec.text) or rec.confidence < LOW_CONFIDENCE_THRESHOLD,
        model_file=meta["source_file"], model_sha256=meta["source_sha256"], created_by=user.id,  # type: ignore[arg-type]
    )
    await e.insert()
    await audit.record(actor_id=user.id, action="prescription.ocr_suggested", target_type="prescription_extraction",  # type: ignore[arg-type]
                       target_id=e.id, patient_id=patient_id,  # type: ignore[arg-type]
                       after={"prescription_id": str(rx.id), "suggested": rec.text, "confidence": rec.confidence})
    return ExtractionOut.build(e)


async def discard(user: User, patient_id: PydanticObjectId, prescription_id: PydanticObjectId,
                  extraction_id: PydanticObjectId) -> ExtractionOut:
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    rx = await _get_rx(patient_id, prescription_id)
    e = await _get_extraction(rx, extraction_id)
    now = utcnow()
    res = await PrescriptionExtraction.get_pymongo_collection().update_one(
        {"_id": e.id, "status": ExtractionStatus.PENDING.value},
        {"$set": {"status": ExtractionStatus.DISCARDED.value, "discarded_by": user.id, "discarded_at": now}},
    )
    if res.modified_count != 1:
        raise _err(status.HTTP_409_CONFLICT, "extraction_not_pending",
                   "This suggestion was already confirmed or discarded.")
    await audit.record(actor_id=user.id, action="prescription.suggestion_discarded",  # type: ignore[arg-type]
                       target_type="prescription_extraction", target_id=e.id, patient_id=patient_id)  # type: ignore[arg-type]
    return ExtractionOut.build(await _get_extraction(rx, extraction_id))


# ---------------------------------------------------------------- confirmation


async def confirm(user: User, patient_id: PydanticObjectId, prescription_id: PydanticObjectId,
                  extraction_id: PydanticObjectId, data: ConfirmRequest) -> ConfirmResult:
    """Creates the medication + schedule from caretaker-confirmed values only."""
    await require_patient_permission(user, patient_id, Permission.MANAGE)
    rx = await _get_rx(patient_id, prescription_id)
    e = await _get_extraction(rx, extraction_id)
    med_in, sch_in = data.medication, data.schedule
    sch_start = sch_in.start_date or med_in.start_date
    sch_end = sch_in.end_date if sch_in.end_date is not None else med_in.end_date

    # Check the schedule against the medication BEFORE writing anything.
    draft = Medication(patient_id=patient_id, **med_in.model_dump(), created_by=user.id, updated_by=user.id)  # type: ignore[arg-type]
    await medication_service._check_schedule(draft, sch_in.times, sch_in.days_of_week, sch_start, sch_end, active=True)  # noqa: SLF001

    # Lock the draft so a double click cannot create the medication twice.
    coll = PrescriptionExtraction.get_pymongo_collection()
    res = await coll.update_one({"_id": e.id, "status": ExtractionStatus.PENDING.value},
                                {"$set": {"status": ExtractionStatus.CONFIRMING.value}})
    if res.modified_count != 1:
        raise _err(status.HTTP_409_CONFLICT, "extraction_not_pending",
                   "This suggestion was already confirmed or discarded.")
    try:
        med = await medication_service.create_medication(user, patient_id, med_in, source=MedicationSource.PRESCRIPTION)
        try:
            sched = await medication_service.create_schedule(user, patient_id, ScheduleCreate(
                medication_id=med.id, times=sch_in.times, days_of_week=sch_in.days_of_week,
                start_date=sch_start, end_date=sch_end, grace_minutes=sch_in.grace_minutes,
            ))
        except Exception:
            # Roll back the medication created a moment ago (it has no schedule or doses yet).
            await Medication.get_pymongo_collection().delete_one({"_id": PydanticObjectId(med.id)})
            await audit.record(actor_id=user.id, action="medication.rolled_back", target_type="medication",  # type: ignore[arg-type]
                               target_id=PydanticObjectId(med.id), patient_id=patient_id,
                               after={"reason": "schedule could not be created during prescription confirmation"})
            raise
    except Exception:
        await coll.update_one({"_id": e.id, "status": ExtractionStatus.CONFIRMING.value},
                              {"$set": {"status": ExtractionStatus.PENDING.value}})
        raise

    now = utcnow()
    corrected = med_in.name.strip().casefold() != e.predicted_text.strip().casefold()
    await coll.update_one({"_id": e.id}, {"$set": {
        "status": ExtractionStatus.CONFIRMED.value, "confirmed_name": med_in.name, "name_corrected": corrected,
        "total_doses": data.total_doses, "medication_id": PydanticObjectId(med.id),
        "schedule_id": PydanticObjectId(sched.id), "confirmed_by": user.id, "confirmed_at": now,
    }})
    await audit.record(actor_id=user.id, action="prescription.medication_confirmed",  # type: ignore[arg-type]
                       target_type="prescription_extraction", target_id=e.id, patient_id=patient_id,  # type: ignore[arg-type]
                       after={"medication_id": med.id, "schedule_id": sched.id, "suggested": e.predicted_text,
                              "confirmed_name": med_in.name, "name_corrected": corrected,
                              "total_doses": data.total_doses, "confirmations": data.confirmations.model_dump()})
    e = await _get_extraction(rx, extraction_id)
    medication = await medication_service.get_medication(user, patient_id, PydanticObjectId(med.id))
    return ConfirmResult(extraction=ExtractionOut.build(e), medication=medication, schedule=sched)
