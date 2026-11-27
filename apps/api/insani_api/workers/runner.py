"""Agent worker. Run with:  python -m insani_api.workers.runner"""

from __future__ import annotations

import asyncio

from insani_api.core.db import async_session_factory, engine
from insani_api.core.logging import configure_logging, logger
from insani_api.services import orchestrator

IDLE_SLEEP_SECONDS = 2.0


async def main() -> None:
    configure_logging()
    logger.info("worker.started")
    try:
        while True:
            run_id = await orchestrator.process_next(async_session_factory)
            if run_id is None:
                await asyncio.sleep(IDLE_SLEEP_SECONDS)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
