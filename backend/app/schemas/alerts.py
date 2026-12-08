"""Phase 6 alert request/response models."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import optional_text


class AlertOut(BaseModel):
    id: str
    patient_id: str
    patient_name: str
    type: str
    severity: str  # info | warning | urgent
    title: str
    message: str  # already reduced to what this viewer may see
    status: str  # open | acknowledged | resolved | dismissed
    read: bool  # by the current user
    acknowledged: bool  # Phase 3 field kept: same as `read`
    acknowledged_by_name: str | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    resolved_automatically: bool
    resolution_note: str | None
    local_date: str | None
    local_time: str | None
    created_at: datetime
    updated_at: datetime
    actions: list[str]  # what this user may do: read, acknowledge, resolve, dismiss
    link: str | None  # in-app page for details, for this viewer


class AlertSummary(BaseModel):
    unread: int  # active alerts this user has not read
    active: int  # open + acknowledged
    urgent_active: int


class AlertNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(None, max_length=500)

    @field_validator("note")
    @classmethod
    def _n(cls, v: str | None) -> str | None:
        return optional_text(v)
