"""Application settings, loaded from environment variables / backend/.env.

Secrets (MONGODB_URI, JWT_SECRET) live only here on the server. They are never
sent to the frontend.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDER_SECRETS = {"change-me", "changeme", "replace-me", "secret"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Elder Health Memory API"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    # Database
    mongodb_uri: str = Field(..., description="MongoDB connection string (Atlas or local)")
    mongodb_db: str = "elder_health_memory"

    # Auth
    jwt_secret: str = Field(..., min_length=32)
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    access_token_minutes: int = Field(15, ge=1, le=60)
    refresh_token_days: int = Field(7, ge=1, le=30)

    # Refresh cookie
    refresh_cookie_name: str = "ehm_refresh"
    cookie_secure: bool = False  # must be True in production (HTTPS)
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"

    # Login throttling (per email + client IP)
    login_max_failures: int = Field(5, ge=1)
    login_lockout_minutes: int = Field(15, ge=1)

    # Care-team invitations
    invitation_expiry_days: int = Field(7, ge=1, le=30)
    # Phase 3: in-process job that generates planned doses and marks missed ones.
    # Off in tests (tests drive it directly with a fixed clock).
    dose_job_enabled: bool = True
    dose_job_interval_seconds: int = Field(60, ge=10, le=3600)
    # Phase 4: reminder devices
    device_pairing_minutes: int = Field(10, ge=2, le=60)
    device_offline_minutes: int = Field(15, ge=2, le=1440)  # no contact for this long = offline
    pairing_max_failures: int = Field(5, ge=1, le=50)
    # Phase 6: alert rules (checked by the same background job)
    alert_battery_low_pct: int = Field(15, ge=1, le=90)  # only if the device reports a battery level
    alert_adherence_window_days: int = Field(7, ge=1, le=30)
    alert_adherence_min_doses: int = Field(4, ge=1, le=100)  # don't judge on fewer decided doses
    alert_adherence_low_pct: int = Field(70, ge=1, le=100)  # taken / decided below this = alert
    alert_adherence_ok_pct: int = Field(80, ge=1, le=100)  # back at or above this = resolved automatically
    pairing_lockout_minutes: int = Field(15, ge=1, le=1440)

    # Phase 4: Firebase Realtime Database as the real-time device transport.
    # MongoDB stays the source of truth. All Firebase credentials are backend-only.
    firebase_enabled: bool = False
    firebase_project_id: str | None = None
    firebase_database_url: str | None = None  # e.g. https://<project>-default-rtdb.<region>.firebasedatabase.app
    # Path to the service-account JSON file, kept OUTSIDE the repository. Not needed
    # when FIREBASE_DATABASE_EMULATOR_HOST / FIREBASE_AUTH_EMULATOR_HOST are set (emulator).
    firebase_credentials_file: str | None = None
    # Public Web API key, given to devices so they can exchange their custom token.
    # It identifies the project; it is not a secret (security rules protect the data).
    firebase_web_api_key: str | None = None
    firebase_sync_interval_seconds: int = Field(5, ge=1, le=300)

    # Private file storage (prescription images; later voice clips). Development uses a
    # local folder that is never served statically; files are returned only through
    # authenticated, permission-checked endpoints. Relative paths are relative to backend/.
    private_storage_dir: str = "storage"
    # Phase 7: prescription images
    prescription_max_mb: int = Field(8, ge=1, le=25)
    # Phase 5: family voice clips. Each device clip is at most 15 s of 16 kHz 16-bit mono WAV
    # (480 044 bytes). 6 clips = 2.75 MiB, which fits the 3.375 MiB file-system partition of the
    # Arduino-ESP32 default 16 MB layout (see docs/PHASE5.md for the flash budget).
    voice_upload_max_mb: int = Field(4, ge=1, le=20)
    voice_max_approved_per_patient: int = Field(6, ge=1, le=50)
    voice_max_pending_per_patient: int = Field(10, ge=1, le=50)

    # CORS: comma-separated list of allowed browser origins
    cors_origins: str = "http://localhost:5173"

    @field_validator("jwt_secret")
    @classmethod
    def _reject_placeholder_secret(cls, value: str) -> str:
        if value.strip().lower() in _PLACEHOLDER_SECRETS or "change-me" in value.lower():
            raise ValueError("JWT_SECRET is a placeholder; generate a real random secret")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def validate_for_production(self) -> None:
        if self.app_env == "production":
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
            if "*" in self.cors_origin_list:
                raise ValueError("CORS_ORIGINS must not contain '*' in production")


@lru_cache
def get_settings() -> Settings:
    settings = Settings()  # type: ignore[call-arg]
    settings.validate_for_production()
    return settings
