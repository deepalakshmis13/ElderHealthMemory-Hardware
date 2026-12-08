"""Request/response models for care-team members and invitations."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.time import utcnow
from app.models.invitation import Invitation, InvitationRole, InvitationStatus
from app.models.patient_membership import Permissions
from app.schemas.common import normalise_email, optional_text


class GuardianPermissions(BaseModel):
    """What a caretaker can grant a guardian. `manage` is deliberately absent:
    guardians can never be given management rights."""

    model_config = ConfigDict(extra="forbid")

    view_medications: bool = True
    view_adherence: bool = True
    view_mood: bool = False
    view_journal: bool = False
    record_voice: bool = True
    receive_alerts: bool = True

    def to_permissions(self) -> Permissions:
        return Permissions(**self.model_dump(), manage=False)


class InvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role: InvitationRole
    relationship: str | None = Field(None, max_length=50)
    # Only used for guardian invitations; ignored for "self".
    permissions: GuardianPermissions = Field(default_factory=GuardianPermissions)

    @field_validator("email", mode="before")
    @classmethod
    def _email(cls, v: object) -> object:
        return normalise_email(v)

    @field_validator("relationship")
    @classmethod
    def _rel(cls, v: str | None) -> str | None:
        return optional_text(v)


class AcceptByToken(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=20, max_length=200)


def effective_status(inv: Invitation) -> InvitationStatus:
    if inv.status == InvitationStatus.PENDING and inv.expires_at <= utcnow():
        return InvitationStatus.EXPIRED
    return inv.status


class InvitationOut(BaseModel):
    id: str
    patient_id: str
    patient_name: str
    email: EmailStr
    role: InvitationRole
    relationship: str | None
    permissions: Permissions
    status: InvitationStatus
    expires_at: datetime
    created_at: datetime
    accepted_at: datetime | None
    invited_by: str

    @classmethod
    def build(cls, inv: Invitation, patient_name: str, invited_by: str) -> "InvitationOut":
        return cls(
            id=str(inv.id),
            patient_id=str(inv.patient_id),
            patient_name=patient_name,
            email=inv.email,
            role=inv.role,
            relationship=inv.relationship,
            permissions=inv.permissions,
            status=effective_status(inv),
            expires_at=inv.expires_at,
            created_at=inv.created_at,
            accepted_at=inv.accepted_at,
            invited_by=invited_by,
        )


class InvitationCreated(BaseModel):
    invitation: InvitationOut
    # The raw token is returned exactly once, to the inviting caretaker, so they can
    # share the link. It is never stored or logged.
    invite_token: str
    delivery: str = "manual_link"
    message: str = (
        "No email service is configured, so no email was sent. "
        "Copy the invitation link and share it with the invitee."
    )


class AcceptResult(BaseModel):
    patient_id: str
    patient_name: str
    role: str


class MemberOut(BaseModel):
    user_id: str
    name: str
    email: EmailStr
    role: str
    relationship: str | None
    permissions: Permissions
    status: str
    joined_at: datetime


class MemberUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permissions: GuardianPermissions | None = None
    relationship: str | None = Field(None, max_length=50)

    @field_validator("relationship")
    @classmethod
    def _rel(cls, v: str | None) -> str | None:
        return optional_text(v)
