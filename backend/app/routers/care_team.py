"""/api/patients/{pid}/members and /invitations (manager side) and
/api/invitations (invitee side)."""

from beanie import PydanticObjectId
from fastapi import APIRouter, Depends, Response, status

from app.config import Settings, get_settings
from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.auth import MessageResponse
from app.schemas.care_team import (
    AcceptByToken,
    AcceptResult,
    InvitationCreate,
    InvitationCreated,
    InvitationOut,
    MemberOut,
    MemberUpdate,
)
from app.services import care_team_service as svc

patient_team = APIRouter(prefix="/patients/{patient_id}", tags=["care team"])
invitations = APIRouter(prefix="/invitations", tags=["invitations"])


# ------------------------------------------------ manager side (requires manage)

@patient_team.get("/members", response_model=list[MemberOut])
async def list_members(patient_id: PydanticObjectId, user: User = Depends(get_current_user)) -> list[MemberOut]:
    return await svc.list_members(user, patient_id)


@patient_team.patch("/members/{member_user_id}", response_model=MemberOut)
async def update_member(
    patient_id: PydanticObjectId,
    member_user_id: PydanticObjectId,
    data: MemberUpdate,
    user: User = Depends(get_current_user),
) -> MemberOut:
    return await svc.update_member(user, patient_id, member_user_id, data)


@patient_team.delete("/members/{member_user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    patient_id: PydanticObjectId, member_user_id: PydanticObjectId, user: User = Depends(get_current_user)
) -> Response:
    await svc.remove_member(user, patient_id, member_user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@patient_team.post("/invitations", response_model=InvitationCreated, status_code=status.HTTP_201_CREATED)
async def create_invitation(
    patient_id: PydanticObjectId,
    data: InvitationCreate,
    user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> InvitationCreated:
    return await svc.create_invitation(user, patient_id, data, settings)


@patient_team.get("/invitations", response_model=list[InvitationOut])
async def list_invitations(patient_id: PydanticObjectId, user: User = Depends(get_current_user)) -> list[InvitationOut]:
    return await svc.list_patient_invitations(user, patient_id)


@patient_team.post("/invitations/{invitation_id}/revoke", response_model=InvitationOut)
async def revoke_invitation(
    patient_id: PydanticObjectId, invitation_id: PydanticObjectId, user: User = Depends(get_current_user)
) -> InvitationOut:
    return await svc.revoke_invitation(user, patient_id, invitation_id)


# ------------------------------------------------ invitee side

@invitations.get("/mine", response_model=list[InvitationOut])
async def my_invitations(user: User = Depends(get_current_user)) -> list[InvitationOut]:
    """Pending, unexpired invitations addressed to the signed-in account."""
    return await svc.list_my_invitations(user)


@invitations.post("/accept", response_model=AcceptResult)
async def accept_with_token(data: AcceptByToken, user: User = Depends(get_current_user)) -> AcceptResult:
    """Accept via the shared link. The token travels in the body, never the URL,
    so it cannot end up in request logs."""
    return await svc.accept_by_token(user, data.token)


@invitations.post("/{invitation_id}/accept", response_model=AcceptResult)
async def accept_from_dashboard(
    invitation_id: PydanticObjectId, user: User = Depends(get_current_user)
) -> AcceptResult:
    return await svc.accept_by_id(user, invitation_id)


@invitations.post("/{invitation_id}/decline", response_model=MessageResponse)
async def decline(invitation_id: PydanticObjectId, user: User = Depends(get_current_user)) -> MessageResponse:
    await svc.decline_invitation(user, invitation_id)
    return MessageResponse(message="Invitation declined")
