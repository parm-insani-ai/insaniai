"""Agent worker. Run with:  python -m insani_api.workers.runner"""

from __future__ import annotations

import asyncio
import time

from insani_api.core.db import async_session_factory, engine
from insani_api.core.logging import configure_logging, logger
from insani_api.services import orchestrator

IDLE_SLEEP_SECONDS = 2.0
SCHEDULE_CHECK_SECONDS = 60.0


async def main() -> None:
    configure_logging()
    logger.info("worker.started")
    try:
        last_schedule_check = 0.0
        while True:
            if time.monotonic() - last_schedule_check > SCHEDULE_CHECK_SECONDS:
                last_schedule_check = time.monotonic()
                queued = await orchestrator.enqueue_scheduled(async_session_factory)
                if queued:
                    logger.info("worker.scheduled_discovery", queued=queued)
            run_id = await orchestrator.process_next(async_session_factory)
            if run_id is None:
                await asyncio.sleep(IDLE_SLEEP_SECONDS)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
