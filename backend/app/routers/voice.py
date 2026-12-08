"""Phase 5 API: family voice reminder recordings (see app/services/voice_service.py for rules)."""

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status

from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.medications import ScheduleOut
from app.schemas.voice import AssignRequest, RejectRequest, VoiceLimits, VoiceOut
from app.services import voice_service

router = APIRouter(prefix="/patients/{patient_id}", tags=["voice"])


@router.post("/voice-recordings", response_model=VoiceOut, status_code=status.HTTP_201_CREATED)
async def upload(patient_id: PydanticObjectId, title: str = Form(...), file: UploadFile = File(...),
                 user: User = Depends(get_current_user)) -> VoiceOut:
    """Multipart: `title` + `file` (PCM WAV). Converted to 16 kHz 16-bit mono, 1–15 s.
    Requires `record_voice`. Guardian clips wait for caretaker approval."""
    return await voice_service.upload(user, patient_id, title, file)


@router.get("/voice-recordings", response_model=list[VoiceOut])
async def list_recordings(patient_id: PydanticObjectId, user: User = Depends(get_current_user)) -> list[VoiceOut]:
    return await voice_service.list_recordings(user, patient_id)


@router.get("/voice-recordings/limits", response_model=VoiceLimits)
async def limits(patient_id: PydanticObjectId, user: User = Depends(get_current_user)) -> VoiceLimits:
    return await voice_service.limits(user, patient_id)


@router.get("/voice-recordings/{recording_id}/audio")
async def play(patient_id: PydanticObjectId, recording_id: PydanticObjectId,
               user: User = Depends(get_current_user)) -> Response:
    data = await voice_service.play(user, patient_id, recording_id)
    return Response(content=data, media_type="audio/wav",
                    headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/voice-recordings/{recording_id}/approve", response_model=VoiceOut)
async def approve(patient_id: PydanticObjectId, recording_id: PydanticObjectId,
                  user: User = Depends(get_current_user)) -> VoiceOut:
    return await voice_service.approve(user, patient_id, recording_id)


@router.post("/voice-recordings/{recording_id}/reject", response_model=VoiceOut)
async def reject(patient_id: PydanticObjectId, recording_id: PydanticObjectId, data: RejectRequest,
                 user: User = Depends(get_current_user)) -> VoiceOut:
    return await voice_service.reject(user, patient_id, recording_id, data)


@router.delete("/voice-recordings/{recording_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(patient_id: PydanticObjectId, recording_id: PydanticObjectId,
                 user: User = Depends(get_current_user)) -> Response:
    await voice_service.delete(user, patient_id, recording_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/voice-default", response_model=list[VoiceOut])
async def set_default(patient_id: PydanticObjectId, data: AssignRequest,
                      user: User = Depends(get_current_user)) -> list[VoiceOut]:
    """The clip played when a schedule has none of its own (`recording_id: null` to clear)."""
    return await voice_service.set_default(user, patient_id, data)


@router.put("/schedules/{schedule_id}/voice", response_model=ScheduleOut)
async def assign(patient_id: PydanticObjectId, schedule_id: PydanticObjectId, data: AssignRequest,
                 user: User = Depends(get_current_user)) -> ScheduleOut:
    return await voice_service.assign_to_schedule(user, patient_id, schedule_id, data)
