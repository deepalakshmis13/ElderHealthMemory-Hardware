"""Role-scoped home endpoints: one per account type.

Each returns the signed-in user's real data from MongoDB: their profile and
the patient memberships linked to their account. In Phase 1 nobody can create
patients yet, so the list is empty until Phase 2; nothing here is hard-coded.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.deps import require_roles
from app.models.patient_membership import MembershipStatus, PatientMembership
from app.models.user import AccountType, User
from app.schemas.auth import UserOut

router = APIRouter(tags=["home"])


class MembershipOut(BaseModel):
    patient_id: str
    role: str
    relationship: str | None
    status: str


class HomeResponse(BaseModel):
    user: UserOut
    active_patient_count: int
    memberships: list[MembershipOut]


async def _home(user: User) -> HomeResponse:
    rows = await PatientMembership.find(
        PatientMembership.user_id == user.id,
        PatientMembership.status != MembershipStatus.REVOKED,
    ).to_list()
    return HomeResponse(
        user=UserOut.from_user(user),
        active_patient_count=sum(1 for m in rows if m.status == MembershipStatus.ACTIVE),
        memberships=[
            MembershipOut(
                patient_id=str(m.patient_id),
                role=m.role.value,
                relationship=m.relationship,
                status=m.status.value,
            )
            for m in rows
        ],
    )


@router.get("/caretaker/home", response_model=HomeResponse)
async def caretaker_home(user: User = Depends(require_roles(AccountType.CARETAKER))) -> HomeResponse:
    return await _home(user)


@router.get("/guardian/home", response_model=HomeResponse)
async def guardian_home(user: User = Depends(require_roles(AccountType.GUARDIAN))) -> HomeResponse:
    return await _home(user)


@router.get("/patient/home", response_model=HomeResponse)
async def patient_home(user: User = Depends(require_roles(AccountType.PATIENT))) -> HomeResponse:
    return await _home(user)
