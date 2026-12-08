"""Request/response models for patient profiles."""

from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.time import utcnow
from app.models.patient import EmergencyContact, Patient
from app.models.patient_membership import PatientMembership, Permissions
from app.schemas.common import optional_text, required_text, validate_phone

MIN_BIRTH_DATE = date(1900, 1, 1)


def _validate_dob(value: date) -> date:
    if value > utcnow().date():
        raise ValueError("Date of birth cannot be in the future")
    if value < MIN_BIRTH_DATE:
        raise ValueError("Date of birth must be after 1900")
    return value


def _validate_timezone(value: str) -> str:
    value = value.strip()
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Unknown time zone, e.g. Asia/Kolkata") from exc
    return value


class EmergencyContactIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=100)
    relationship: str | None = Field(None, max_length=50)
    phone: str = Field(..., max_length=20)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return required_text(v, "Contact name")

    @field_validator("relationship")
    @classmethod
    def _rel(cls, v: str | None) -> str | None:
        return optional_text(v)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        return validate_phone(v, required=True)  # type: ignore[return-value]


class _PatientFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("full_name", check_fields=False)
    @classmethod
    def _full_name(cls, v: str | None) -> str | None:
        return None if v is None else required_text(v, "Full name")

    @field_validator("preferred_name", "address", check_fields=False)
    @classmethod
    def _optional(cls, v: str | None) -> str | None:
        return optional_text(v)

    @field_validator("language", check_fields=False)
    @classmethod
    def _language(cls, v: str | None) -> str | None:
        return None if v is None else required_text(v, "Language")

    @field_validator("phone", check_fields=False)
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return validate_phone(v)

    @field_validator("date_of_birth", check_fields=False)
    @classmethod
    def _dob(cls, v: date | None) -> date | None:
        return None if v is None else _validate_dob(v)

    @field_validator("timezone", check_fields=False)
    @classmethod
    def _tz(cls, v: str | None) -> str | None:
        return None if v is None else _validate_timezone(v)


class PatientCreate(_PatientFields):
    full_name: str = Field(..., min_length=1, max_length=100)
    preferred_name: str | None = Field(None, max_length=50)
    date_of_birth: date
    phone: str | None = Field(None, max_length=20)
    address: str | None = Field(None, max_length=300)
    timezone: str = Field("Asia/Kolkata", max_length=64)
    language: str = Field("English", min_length=1, max_length=30)
    emergency_contact: EmergencyContactIn | None = None


class PatientUpdate(_PatientFields):
    """Partial update. Send only the fields to change; `null` clears an optional field."""

    full_name: str | None = Field(None, min_length=1, max_length=100)
    preferred_name: str | None = Field(None, max_length=50)
    date_of_birth: date | None = None
    phone: str | None = Field(None, max_length=20)
    address: str | None = Field(None, max_length=300)
    timezone: str | None = Field(None, max_length=64)
    language: str | None = Field(None, min_length=1, max_length=30)
    emergency_contact: EmergencyContactIn | None = None


# Fields that may be changed but never cleared with null in a PatientUpdate.
NON_NULLABLE_UPDATE_FIELDS = frozenset({"full_name", "date_of_birth", "timezone", "language"})


def age_on(dob: date, today: date) -> int:
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


class AccessOut(BaseModel):
    """The requesting user's own relationship to the patient."""

    role: str
    relationship: str | None
    permissions: Permissions
    can_manage: bool


class PatientOut(BaseModel):
    id: str
    full_name: str
    preferred_name: str | None
    date_of_birth: date
    age: int
    phone: str | None
    address: str | None
    timezone: str
    language: str
    emergency_contact: EmergencyContact | None
    has_linked_account: bool
    created_at: datetime
    updated_at: datetime
    my_access: AccessOut

    @classmethod
    def build(cls, patient: Patient, membership: PatientMembership, can_manage: bool) -> "PatientOut":
        return cls(
            id=str(patient.id),
            full_name=patient.full_name,
            preferred_name=patient.preferred_name,
            date_of_birth=patient.date_of_birth,
            age=age_on(patient.date_of_birth, utcnow().date()),
            phone=patient.phone,
            address=patient.address,
            timezone=patient.timezone,
            language=patient.language,
            emergency_contact=patient.emergency_contact,
            has_linked_account=patient.user_id is not None,
            created_at=patient.created_at,
            updated_at=patient.updated_at,
            my_access=AccessOut(
                role=membership.role.value,
                relationship=membership.relationship,
                permissions=membership.permissions,
                can_manage=can_manage,
            ),
        )


class CareTeamCounts(BaseModel):
    guardians: int
    pending_invitations: int


class PatientListItem(PatientOut):
    # Only filled in for patients the requester manages.
    care_team: CareTeamCounts | None = None
