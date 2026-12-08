"""Background loop that keeps Firebase and MongoDB in step (see firebase_bridge)."""

import asyncio
import logging

from app.services import firebase_bridge
from app.services.realtime import get_store

logger = logging.getLogger(__name__)


async def _loop(interval: int) -> None:
    store = get_store()  # validates the Firebase configuration at startup
    while True:
        try:
            await firebase_bridge.sync_all(store)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - keep the loop alive
            logger.exception("Firebase sync cycle failed")
        await asyncio.sleep(interval)


def start(interval: int) -> asyncio.Task:
    logger.info("Firebase sync job started (every %ss)", interval)
    return asyncio.create_task(_loop(interval), name="firebase-sync")
