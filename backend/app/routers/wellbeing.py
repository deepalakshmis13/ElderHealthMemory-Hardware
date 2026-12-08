"""Phase 8 API: mood check-ins, journal, breathing/messages, help requests, caretaker overview.

Access rules are in app/services/wellbeing_service.py. Nothing here is a diagnosis.
"""

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status

from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.wellbeing import (
    ActivityIn,
    FlagOut,
    HelpIn,
    HelpResult,
    JournalOut,
    JournalUpdate,
    MoodIn,
    MoodOut,
    MoodResult,
    OverviewOut,
    ReviewIn,
    TodayOut,
)
from app.services import wellbeing_service as svc

router = APIRouter(prefix="/patients/{patient_id}/wellbeing", tags=["wellbeing"])


@router.get("/today", response_model=TodayOut)
async def today(patient_id: PydanticObjectId, user: User = Depends(get_current_user)) -> TodayOut:
    """Patient's own account: today's message, today's mood, breathing exercises, help numbers."""
    return await svc.today(user, patient_id)


@router.post("/moods", response_model=MoodResult)
async def check_in(patient_id: PydanticObjectId, data: MoodIn, user: User = Depends(get_current_user)) -> MoodResult:
    """One check-in per local day; checking in again the same day updates it."""
    return await svc.check_in(user, patient_id, data)


@router.get("/moods", response_model=list[MoodOut])
async def moods(patient_id: PydanticObjectId, days: int = Query(30, ge=1, le=365),
                user: User = Depends(get_current_user)) -> list[MoodOut]:
    return await svc.list_moods(user, patient_id, days)


@router.post("/journal", response_model=JournalOut, status_code=status.HTTP_201_CREATED)
async def create_journal(
    patient_id: PydanticObjectId,
    text: str = Form(""),
    visibility: str = Form("private"),
    transcript_source: str = Form("typed"),
    file: UploadFile | None = File(None),
    user: User = Depends(get_current_user),
) -> JournalOut:
    """Multipart: `text`, `visibility` (private|caretaker|care_team), `transcript_source`
    (typed|browser_speech), optional `file` (PCM WAV, up to 2 minutes)."""
    return await svc.create_journal(user, patient_id, text, visibility, transcript_source, file)


@router.get("/journal", response_model=list[JournalOut])
async def list_journal(patient_id: PydanticObjectId, user: User = Depends(get_current_user)) -> list[JournalOut]:
    return await svc.list_journal(user, patient_id)


@router.get("/journal/{entry_id}/audio")
async def journal_audio(patient_id: PydanticObjectId, entry_id: PydanticObjectId,
                        user: User = Depends(get_current_user)) -> Response:
    data = await svc.journal_audio(user, patient_id, entry_id)
    return Response(content=data, media_type="audio/wav",
                    headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.patch("/journal/{entry_id}", response_model=JournalOut)
async def update_journal(patient_id: PydanticObjectId, entry_id: PydanticObjectId, data: JournalUpdate,
                         user: User = Depends(get_current_user)) -> JournalOut:
    return await svc.update_journal(user, patient_id, entry_id, data)


@router.delete("/journal/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_journal(patient_id: PydanticObjectId, entry_id: PydanticObjectId,
                         user: User = Depends(get_current_user)) -> Response:
    await svc.delete_journal(user, patient_id, entry_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/activities", status_code=status.HTTP_201_CREATED)
async def log_activity(patient_id: PydanticObjectId, data: ActivityIn, user: User = Depends(get_current_user)) -> dict:
    return await svc.log_activity(user, patient_id, data)


@router.post("/help", response_model=HelpResult)
async def help_request(patient_id: PydanticObjectId, data: HelpIn, user: User = Depends(get_current_user)) -> HelpResult:
    """Patient asks to talk to someone: an urgent prompt on the caretaker's wellbeing page."""
    return await svc.help_request(user, patient_id, data)


@router.get("/overview", response_model=OverviewOut)
async def overview(patient_id: PydanticObjectId, user: User = Depends(get_current_user)) -> OverviewOut:
    """14-day mood trend and activity counts (needs `view_mood`). Concern prompts: caretaker only."""
    return await svc.overview(user, patient_id)


@router.post("/flags/{flag_id}/review", response_model=FlagOut)
async def review_flag(patient_id: PydanticObjectId, flag_id: PydanticObjectId, data: ReviewIn,
                      user: User = Depends(get_current_user)) -> FlagOut:
    return await svc.review_flag(user, patient_id, flag_id, data)
