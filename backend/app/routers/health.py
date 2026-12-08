from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.db import ping_db

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> JSONResponse:
    """Liveness + database reachability. Contains no sensitive data."""
    db_ok = await ping_db()
    return JSONResponse(
        status_code=200 if db_ok else 503,
        content={"status": "ok" if db_ok else "degraded", "database": "up" if db_ok else "down"},
    )
