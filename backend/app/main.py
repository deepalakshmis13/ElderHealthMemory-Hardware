"""FastAPI application factory.

Run locally (from backend/):
    .venv\\Scripts\\python -m uvicorn app.main:app --reload --port 8000
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import RequestLogMiddleware, configure_logging
from app.db import close_db, init_db
from app.routers import alerts, auth, care_team, devices, health, home, medications, patients, prescriptions, voice, wellbeing
from app.services import alert_service, dose_job, firebase_job
from app.services.login_throttle import LoginThrottle

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, *, connect_db: bool = True) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        job = None
        fb_job = None
        if connect_db:
            await init_db(settings)
            await alert_service.migrate_legacy()  # Phase 6: give Phase 3 alerts a status
            if settings.dose_job_enabled and settings.app_env != "test":
                job = dose_job.start(settings.dose_job_interval_seconds)
            if settings.firebase_enabled and settings.app_env != "test":
                fb_job = firebase_job.start(settings.firebase_sync_interval_seconds)
        logger.info("%s started (env=%s)", settings.app_name, settings.app_env)
        yield
        await dose_job.stop(job)
        await dose_job.stop(fb_job)
        if connect_db:
            await close_db()

    is_prod = settings.app_env == "production"
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
        # Interactive docs only outside production
        docs_url=None if is_prod else "/docs",
        redoc_url=None,
        openapi_url=None if is_prod else "/openapi.json",
    )
    app.state.login_throttle = LoginThrottle(
        settings.login_max_failures, settings.login_lockout_minutes * 60
    )
    # Phase 4: wrong pairing codes per caretaker; device registrations per device_uid
    app.state.pairing_throttle = LoginThrottle(settings.pairing_max_failures, settings.pairing_lockout_minutes * 60)
    app.state.device_register_throttle = LoginThrottle(10, 3600)

    app.add_middleware(RequestLogMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,  # needed for the httpOnly refresh cookie
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    register_exception_handlers(app)

    api = APIRouter(prefix="/api")
    api.include_router(health.router)
    api.include_router(auth.router)
    api.include_router(home.router)
    api.include_router(patients.router)
    api.include_router(care_team.patient_team)
    api.include_router(care_team.invitations)
    api.include_router(medications.patient_meds)
    api.include_router(alerts.router)
    api.include_router(devices.my_devices)
    api.include_router(devices.patient_devices)
    api.include_router(devices.device_api)
    api.include_router(prescriptions.router)
    api.include_router(voice.router)
    api.include_router(wellbeing.router)
    app.include_router(api)
    return app


app = create_app()
