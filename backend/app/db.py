"""MongoDB connection and Beanie ODM initialisation."""

import logging

from beanie import init_beanie
from pymongo import AsyncMongoClient

from app.config import Settings
from app.models import DOCUMENT_MODELS

logger = logging.getLogger(__name__)

_client: AsyncMongoClient | None = None


async def init_db(settings: Settings) -> AsyncMongoClient:
    """Connect to MongoDB, verify the connection and register document models."""
    global _client
    client: AsyncMongoClient = AsyncMongoClient(
        settings.mongodb_uri,
        serverSelectionTimeoutMS=5000,
        tz_aware=True,
        appname="elder-health-memory",
    )
    await client.admin.command("ping")
    await init_beanie(database=client[settings.mongodb_db], document_models=DOCUMENT_MODELS)
    _client = client
    logger.info("Connected to MongoDB database '%s'", settings.mongodb_db)
    return client


async def close_db() -> None:
    global _client
    if _client is not None:
        await _client.close()
        _client = None
        logger.info("MongoDB connection closed")


async def ping_db() -> bool:
    if _client is None:
        return False
    try:
        await _client.admin.command("ping")
        return True
    except Exception:  # noqa: BLE001 - health check must never raise
        return False
