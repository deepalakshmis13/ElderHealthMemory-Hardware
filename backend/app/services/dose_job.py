"""Background dose job: every `dose_job_interval_seconds`, generate planned doses
48 h ahead, mark unanswered doses missed (creating in-app alerts), then run the
Phase 6 alert rules (device offline/clock/battery, low adherence, wellbeing prompts).

A plain asyncio task inside the API process (no extra dependency). Every step is
idempotent (unique dose_key, conditional status updates, unique alert keys), so
running it more than once, or alongside on-demand refreshes, is safe.
"""

import asyncio
import contextlib
import logging

from app.services import alert_service, dose_service

logger = logging.getLogger(__name__)


async def _loop(interval: int) -> None:
    while True:
        try:
            await dose_service.run_cycle()
            await alert_service.run_checks()  # Phase 6: device, adherence and wellbeing rules
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - keep the job alive
            logger.exception("Dose job cycle failed")
        await asyncio.sleep(interval)


def start(interval: int) -> asyncio.Task:
    logger.info("Dose job started (every %ss)", interval)
    return asyncio.create_task(_loop(interval), name="dose-job")


async def stop(task: asyncio.Task | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
