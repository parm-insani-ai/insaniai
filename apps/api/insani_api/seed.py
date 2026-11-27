"""Load the MOCK Halifax dataset. Run with:  python -m insani_api.seed

Queues and executes both discovery agents for every organization. Safe to
run repeatedly (ingest is idempotent). The data is fictional and the UI
labels it MOCK. Create the first admin in the web UI before running this.
"""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from insani_api.core.config import settings
from insani_api.core.db import async_session_factory, engine
from insani_api.models import AgentRun, Organization
from insani_api.services import orchestrator
from insani_api.services.ingest_service import ensure_categories


async def main() -> None:
    if not settings.discovery_mock:
        raise SystemExit("DISCOVERY_MOCK is false: refusing to load mock data.")
    async with async_session_factory() as db:
        await ensure_categories(db)
        orgs = (await db.execute(select(Organization))).scalars().all()
        if not orgs:
            raise SystemExit("No organization yet. Create the first admin in the web UI, then rerun.")
        ids = []
        for org in orgs:
            for agent in ("discovery_dev", "discovery_biz"):
                run, _ = await orchestrator.enqueue(
                    db, organization_id=org.id, agent=agent, inputs={}
                )
                ids.append(run.id)
        await db.commit()
    while await orchestrator.process_next(async_session_factory):
        pass
    async with async_session_factory() as db:
        for run in (await db.execute(select(AgentRun).where(AgentRun.id.in_(ids)))).scalars():
            print(f"{run.agent}: {run.status} {run.outputs_json or run.error_message}")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
