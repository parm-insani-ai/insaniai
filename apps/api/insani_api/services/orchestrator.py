"""Agent orchestration and the durable job queue.

The queue is the `agent_runs` table itself (ADR 007): a run is durable the
moment it is committed as `queued`. Workers claim rows with
`FOR UPDATE SKIP LOCKED`, so several workers can run safely and a crash
never loses a job. Runs left `running` past their time budget are
re-queued.

Agents get a context holding only the tools they declare. Tools are
closures over a database session and the services layer; agents never see
the session or the ORM.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import Integer, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from insani_api.adapters.discovery import (
    hrm_permits,
    hrm_planning,
    mock_businesses,
    mock_hrm,
    ns_tenders,
)
from insani_api.agents.base import Agent, AgentBudget, AgentContext, BudgetExceeded
from insani_api.agents.diagnostic import DiagnosticAgent
from insani_api.adapters.llm import company_research
from insani_api.agents.discovery import BusinessDiscoveryAgent, DevelopmentDiscoveryAgent
from insani_api.agents.opportunities import MarketIntelligenceAgent, OpportunityMatchingAgent
from insani_api.agents.autopilot import AutopilotAgent
from insani_api.agents.outreach import BusinessDevelopmentAgent
from insani_api.agents.procurement import BidEvaluationAgent
from insani_api.agents.research import CompanyResearchAgent
from insani_api.core.config import settings
from insani_api.core.logging import logger
from insani_api.models import (
    AgentRun,
    AgentRunStatus,
    AuditLog,
    Company,
    Contact,
    Evidence,
    MarketplaceCategory,
    OpportunityMatch,
    Organization,
    ProcurementEvent,
)
from insani_api.services import (
    approval_service,
    ingest_service,
    intelligence_service,
    matching_service,
    outreach_service,
    procurement_service,
    research_service,
    resolution_service,
    today_service,
)

MAX_ATTEMPTS = 3
AUTOPILOT_DEFAULTS = {"enabled": False, "research_dollars_per_day": 0.0, "min_project_value": 20_000_000}
SOURCE_PAUSE_SECONDS = 1.0

AGENTS: dict[str, Agent] = {
    a.name: a
    for a in (
        DevelopmentDiscoveryAgent(),
        BusinessDiscoveryAgent(),
        CompanyResearchAgent(),
        MarketIntelligenceAgent(),
        OpportunityMatchingAgent(),
        BusinessDevelopmentAgent(),
        BidEvaluationAgent(),
        AutopilotAgent(),
        DiagnosticAgent(),
    )
}

AGENT_DESCRIPTIONS = {
    "discovery_dev": "Development Discovery (Agent 01) — Halifax permits, planning, subdivisions and land use approvals (live), or mock data",
    "discovery_biz": "Business Discovery (Agent 02) — vendors awarded public construction tenders in Nova Scotia (live), or mock data",
    "research_companies": "Company Research — looks each company up on the web with Claude and stores only facts that carry a source page",
    "market_intelligence": "Market Intelligence (Agents 03 and 05) — infers the trade packages each large development will need and opens an opportunity for each. Inferences, never tenders",
    "opportunity_matching": "Opportunity Matching (Agent 04) — ranks companies for each open opportunity using the weights in Settings",
    "business_development": "Business Development (Agent 06) — drafts outreach to the top-ranked companies for an opportunity. Refuses contacts without recorded consent; every draft waits in Approvals",
    "bid_evaluation": "Bid Evaluation (Agent 08) — compares the bids on a closed request side by side and lists flags. It recommends nothing beyond the facts; the buyer decides the award",
    "autopilot": "Autopilot (Agent 09) — refreshes projects and companies, merges exact duplicates, works out and ranks opportunities for the largest projects, and researches the most-ranked unknown companies within the daily budget. Contacts nobody",
    "diagnostic": "Diagnostic — proposes an internal action to test approvals",
}


class LiveAdapterNotConfigured(RuntimeError):
    pass


def _build_tools(db: AsyncSession, run: AgentRun, budget: AgentBudget | None = None) -> dict:
    """Every tool an agent could be granted, bound to this run."""
    trade_names: dict[str, str] = {}  # filled by _execute before a research run
    parent_budget: list = [budget]  # shared by any step an agent runs inside this run

    async def fetch_developments(
        region: str = "hrm",
        source: str | None = None,
        min_value: int = 1_000_000,
        min_new_lots: int = 5,
        since_years: int = 5,
    ) -> dict:
        src = source or settings.development_source
        halifax = {
            "hrm_permits": lambda: hrm_permits.fetch_developments(min_value=min_value),
            "hrm_planning": lambda: hrm_planning.fetch_planning(since_years=since_years),
            "hrm_subdivisions": lambda: hrm_planning.fetch_subdivisions(
                since_years=since_years, min_new_lots=min_new_lots
            ),
            "hrm_land_use": hrm_planning.fetch_land_use,
        }
        if src == "mock":
            records = await mock_hrm.fetch_developments(region=region)
        elif src == "hrm_all":
            records = []
            for fetch in halifax.values():  # one at a time: the city rate-limits bursts
                records += await fetch()
                await asyncio.sleep(SOURCE_PAUSE_SECONDS)
        elif src in halifax:
            records = await halifax[src]()
        else:
            raise LiveAdapterNotConfigured(f"No development source named '{src}'")
        return {"source": src, "records": records}

    async def fetch_businesses(
        trade: str | None = None, source: str | None = None, since_years: int = 5
    ) -> dict:
        src = source or settings.business_source
        await ingest_service.ensure_categories(db)  # trade list may have grown since setup
        if src == "mock":
            return {"source": src, "records": await mock_businesses.fetch_businesses(trade=trade)}
        if src == "ns_tenders":
            records, skipped = await ns_tenders.fetch_businesses(since_years=since_years)
            if trade:
                records = [r for r in records if trade in r["trades"]]
            return {
                "source": src,
                "records": records,
                "skipped": skipped,
                "skipped_reason": "Vendor name may be a private individual or a placeholder",
            }
        if src == "ns_supply":
            records, skipped = await ns_tenders.fetch_suppliers(since_years=since_years)
            return {"source": src, "records": records, "skipped": skipped,
                    "skipped_reason": "Vendor name may be a private individual or a placeholder"}
        # Never fall back to mock data when something else was asked for.
        raise LiveAdapterNotConfigured(f"No business source named '{src}'")

    async def companies_to_research(limit: int = 10, company_ids: list[str] | None = None) -> list[dict]:
        awards = (
            select(Evidence.entity_id, func.max(Evidence.extracted_value).label("n"))
            .where(Evidence.entity_type == "company", Evidence.field_name == "public_construction_awards")
            .group_by(Evidence.entity_id)
            .subquery()
        )
        stmt = (
            select(Company.id, Company.legal_name)
            .outerjoin(awards, awards.c.entity_id == Company.id)
            .where(Company.organization_id == run.organization_id)
        )
        if company_ids:
            stmt = stmt.where(Company.id.in_([uuid.UUID(i) for i in company_ids]))
        else:
            stmt = stmt.where(Company.research_status == "", Company.legal_name.not_like("MOCK%"))
        # Most public awards first: the companies an operator is most likely to need.
        stmt = stmt.order_by(
            func.coalesce(cast(awards.c.n, Integer), 0).desc(), Company.legal_name
        ).limit(limit)
        await ingest_service.ensure_categories(db)
        trade_names.update(
            {
                c.slug: c.name
                for c in (
                    await db.execute(
                        select(MarketplaceCategory).where(MarketplaceCategory.category_type == "trade")
                    )
                ).scalars()
            }
        )
        return [{"id": str(i), "legal_name": name} for i, name in await db.execute(stmt)]

    async def look_up_company(company: dict) -> dict:
        # No database access here, so several lookups can run at once.
        client = company_research.make_client()  # fails loudly if no key is configured
        try:
            awards = await ns_tenders.fetch_awards(company["legal_name"])
        except ns_tenders.SourceUnavailable:
            awards = []  # research can still proceed from the web alone
        result = await company_research.research_company(
            company["legal_name"], awards, trade_names, client=client
        )
        return {
            "profile": result.profile,
            "seen_urls": sorted(result.seen_urls),
            "dollars": result.dollars,
            "model": result.model,
        }

    async def save_company_research(
        company_id: str, result: dict | None = None, error: str | None = None
    ) -> dict:
        company = (
            await db.execute(
                select(Company).where(
                    Company.id == uuid.UUID(company_id), Company.organization_id == run.organization_id
                )
            )
        ).scalar_one()
        if result is None:
            company.researched_at = datetime.now(timezone.utc)
            company.research_status, company.research_note = "error", (error or "")[:500]
            stats: dict = {"stored": 0, "dropped": 0, "trades": 0, "status": "error"}
        else:
            stats = await research_service.apply_profile(
                db, company, result["profile"], set(result["seen_urls"]),
                ns_tenders.awards_url(company.legal_name), agent_run_id=run.id,
            )
        # Each company is committed as it finishes: the lookup has been paid for,
        # so a later failure in the same run must not throw it away.
        await db.commit()
        return stats

    async def generate_opportunities(
        min_value: int = 10_000_000, min_units: int = 50, development_ids: list[str] | None = None,
        marketplaces: list[str] | None = None,
    ) -> dict:
        await ingest_service.ensure_categories(db)
        return await intelligence_service.generate(
            db, run.organization_id, min_value=min_value, min_units=min_units,
            development_ids=[uuid.UUID(i) for i in development_ids or []],
            marketplaces=tuple(marketplaces or ("trade",)), agent_run_id=run.id,
        )

    async def match_opportunities(opportunity_ids: list[str] | None = None) -> dict:
        return await matching_service.match(
            db, run.organization_id, opportunity_ids=[uuid.UUID(i) for i in opportunity_ids or []]
        )

    async def outreach_candidates(opportunity_id: str, top_n: int = 3) -> list[dict]:
        """The top-ranked companies for an opportunity, each with its contacts and whether they may be emailed."""
        ranked = (
            await db.execute(
                select(Company)
                .join(OpportunityMatch, OpportunityMatch.company_id == Company.id)
                .where(OpportunityMatch.opportunity_id == uuid.UUID(opportunity_id),
                       Company.organization_id == run.organization_id)
                .order_by(OpportunityMatch.rank, OpportunityMatch.score.desc(), Company.legal_name)
                .limit(top_n)
            )
        ).scalars().all()
        out = []
        for company in ranked:
            await outreach_service.sync_public_mailbox(db, company)
            contacts = (
                await db.execute(select(Contact).where(Contact.company_id == company.id).order_by(Contact.created_at))
            ).scalars().all()
            out.append({
                "company": company.legal_name,
                "contacts": [
                    {"id": str(c.id), "blocked_reason": await outreach_service.eligibility(db, c, company) or ""}
                    for c in contacts
                ],
            })
        return out

    async def draft_outreach(opportunity_id: str, contact_id: str) -> dict:
        try:
            comm, note = await outreach_service.create_draft(
                db, run.organization_id, opportunity_id=uuid.UUID(opportunity_id), contact_id=uuid.UUID(contact_id)
            )
        except outreach_service.OutreachRefused as exc:
            return {"drafted": False, "reason": str(exc)}
        return {"drafted": True, "communication_id": str(comm.id), "drafted_by": comm.drafted_by, "note": note}

    async def compare_bids(procurement_event_id: str) -> dict:
        event = (
            await db.execute(
                select(ProcurementEvent).where(
                    ProcurementEvent.id == uuid.UUID(procurement_event_id),
                    ProcurementEvent.organization_id == run.organization_id,
                )
            )
        ).scalar_one()
        ev = await procurement_service.evaluate(db, event, agent_run_id=run.id)
        return {"bids": len(ev.comparison_json["bids"]), "shortlisted": len(ev.shortlist_json),
                "summary": ev.recommendation_text}

    async def run_step(agent: str, inputs: dict) -> dict:
        """Run another agent as one step of this run, with only that agent's own tools."""
        step = AGENTS[agent]
        sub = AgentContext(agent_run_id=run.id, agent_name=step.name, organization_id=run.organization_id, budget=parent_budget[0])
        for tool_name in step.tools:
            sub.register(tool_name, tools[tool_name])
        return (await step(sub, step.input_schema.model_validate(inputs))).model_dump(mode="json")

    async def merge_exact_duplicates() -> dict:
        merged, skipped = await resolution_service.merge_exact_companies(db, run.organization_id, None)
        return {"merged": merged, "skipped": skipped}

    async def autopilot_settings() -> dict:
        org = (await db.execute(select(Organization).where(Organization.id == run.organization_id))).scalar_one()
        return {**AUTOPILOT_DEFAULTS, **(org.autopilot or {}), "research_available": bool(settings.anthropic_api_key)}

    async def next_actions() -> list[dict]:
        return await today_service.build(db, run.organization_id)

    async def scan_duplicates() -> int:
        return await resolution_service.scan(db, run.organization_id)

    async def upsert_development(record) -> bool:
        _, created = await ingest_service.upsert_development(
            db, run.organization_id, record, agent_run_id=run.id
        )
        return created

    async def upsert_company(record) -> bool:
        _, created = await ingest_service.upsert_company(
            db, run.organization_id, record, agent_run_id=run.id
        )
        return created

    async def propose_action(
        category: str,
        proposed_action: dict,
        supporting_evidence: dict,
        affected_parties: list,
        risk_flags: list,
    ) -> uuid.UUID:
        req = await approval_service.propose(
            db,
            approval_service.ProposeArgs(
                organization_id=run.organization_id,
                category=category,
                proposed_action=proposed_action,
                supporting_evidence=supporting_evidence,
                affected_parties=affected_parties,
                risk_flags=risk_flags,
                target_type="agent_run",
                target_id=run.id,
            ),
        )
        return req.id

    tools = {
        "fetch_developments": fetch_developments,
        "fetch_businesses": fetch_businesses,
        "upsert_development": upsert_development,
        "upsert_company": upsert_company,
        "propose_action": propose_action,
        "scan_duplicates": scan_duplicates,
        "compare_bids": compare_bids,
        "outreach_candidates": outreach_candidates,
        "draft_outreach": draft_outreach,
        "generate_opportunities": generate_opportunities,
        "match_opportunities": match_opportunities,
        "companies_to_research": companies_to_research,
        "look_up_company": look_up_company,
        "save_company_research": save_company_research,
        "run_step": run_step,
        "merge_exact_duplicates": merge_exact_duplicates,
        "autopilot_settings": autopilot_settings,
        "next_actions": next_actions,
    }
    return tools


async def enqueue(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    agent: str,
    inputs: dict,
    idempotency_key: str | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> tuple[AgentRun, bool]:
    """Queue a run. Returns (run, created). Same key returns the same run."""
    if agent not in AGENTS:
        raise KeyError(f"Unknown agent: {agent}")
    validated = AGENTS[agent].input_schema.model_validate(inputs)  # fail fast
    key = idempotency_key or uuid.uuid4().hex
    existing = (
        await db.execute(
            select(AgentRun).where(
                AgentRun.organization_id == organization_id,
                AgentRun.idempotency_key == key,
            )
        )
    ).scalar_one_or_none()
    if existing:
        return existing, False
    run = AgentRun(
        organization_id=organization_id,
        agent=agent,
        status=AgentRunStatus.QUEUED.value,
        idempotency_key=key,
        inputs_json=validated.model_dump(mode="json"),
    )
    db.add(run)
    await db.flush()
    db.add(
        AuditLog(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="agent_run.queued",
            entity_type="agent_run",
            entity_id=run.id,
            after_json={"agent": agent},
        )
    )
    return run, True


async def _claim_next(factory: async_sessionmaker[AsyncSession]) -> uuid.UUID | None:
    now = datetime.now(timezone.utc)
    async with factory() as db:
        # Recover runs whose worker died mid-flight.
        # A run is only presumed dead after twice the longest limit any agent has.
        longest = max([settings.max_agent_seconds_per_run, *(a.max_seconds or 0 for a in AGENTS.values())])
        stale_before = now - timedelta(seconds=longest * 2)
        stale = (
            await db.execute(
                select(AgentRun)
                .where(
                    AgentRun.status == AgentRunStatus.RUNNING.value,
                    AgentRun.started_at < stale_before,
                )
                .with_for_update(skip_locked=True)
            )
        ).scalars().all()
        for run in stale:
            run.status = (
                AgentRunStatus.QUEUED.value
                if run.attempts < MAX_ATTEMPTS
                else AgentRunStatus.FAILED.value
            )
            run.error_message = "Worker did not finish within the time budget"

        run = (
            await db.execute(
                select(AgentRun)
                .join(Organization, Organization.id == AgentRun.organization_id)
                .where(
                    AgentRun.status == AgentRunStatus.QUEUED.value,
                    Organization.agents_paused.is_(False),
                )
                .order_by(AgentRun.created_at)
                .limit(1)
                .with_for_update(of=AgentRun, skip_locked=True)
            )
        ).scalar_one_or_none()
        if run is None:
            await db.commit()
            return None
        run.status = AgentRunStatus.RUNNING.value
        run.attempts += 1
        run.started_at = now
        run.error_message = ""
        await db.commit()
        return run.id


async def _execute(factory: async_sessionmaker[AsyncSession], run_id: uuid.UUID) -> None:
    started = time.monotonic()
    try:
        async with factory() as db:
            run = (await db.execute(select(AgentRun).where(AgentRun.id == run_id))).scalar_one()
            agent = AGENTS[run.agent]
            ctx = AgentContext(
                agent_run_id=run.id,
                agent_name=agent.name,
                organization_id=run.organization_id,
                budget=AgentBudget(
                    max_dollars=settings.max_agent_dollars_per_run,
                    # Tool time is summed across concurrent calls, so this is a loose
                    # backstop; the wall-clock limit below is the real one.
                    max_seconds=(agent.max_seconds or settings.max_agent_seconds_per_run) * 4,
                ),
            )
            all_tools = _build_tools(db, run, ctx.budget)
            for tool_name in agent.tools:  # grant only what the agent declares
                ctx.register(tool_name, all_tools[tool_name])

            inputs = agent.input_schema.model_validate(run.inputs_json)
            output = await asyncio.wait_for(
                agent(ctx, inputs), timeout=agent.max_seconds or settings.max_agent_seconds_per_run
            )
            data = output.model_dump(mode="json")
            run.outputs_json = data
            run.status = (
                AgentRunStatus.BLOCKED_AWAITING_APPROVAL.value
                if data.get("awaiting_approval")
                else AgentRunStatus.SUCCEEDED.value
            )
            run.dollar_cost = ctx.budget.used_dollars
            run.wall_seconds = round(time.monotonic() - started, 2)
            if run.status == AgentRunStatus.SUCCEEDED.value:
                run.completed_at = datetime.now(timezone.utc)
            await db.commit()
    except Exception as exc:  # everything the agent wrote is rolled back
        async with factory() as db:
            run = (await db.execute(select(AgentRun).where(AgentRun.id == run_id))).scalar_one()
            if isinstance(exc, BudgetExceeded):
                run.status = AgentRunStatus.BUDGET_EXCEEDED.value
            elif isinstance(exc, asyncio.TimeoutError):
                run.status = AgentRunStatus.BUDGET_EXCEEDED.value
                exc = RuntimeError("Time budget exceeded")
            elif (
                # Configuration problems will not fix themselves: do not retry.
                isinstance(exc, (LiveAdapterNotConfigured, company_research.LLMNotConfigured))
                or run.attempts >= MAX_ATTEMPTS
            ):
                run.status = AgentRunStatus.FAILED.value
            else:
                run.status = AgentRunStatus.QUEUED.value  # retry
            run.error_message = f"{type(exc).__name__}: {exc}"[:2000]
            run.wall_seconds = round(time.monotonic() - started, 2)
            if run.status != AgentRunStatus.QUEUED.value:
                run.completed_at = datetime.now(timezone.utc)
            await db.commit()
        logger.warning("agent_run.error", run_id=str(run_id), error=str(exc))


async def process_next(factory: async_sessionmaker[AsyncSession]) -> uuid.UUID | None:
    """Claim and execute one queued run. Returns its id, or None if idle."""
    run_id = await _claim_next(factory)
    if run_id is not None:
        await _execute(factory, run_id)
    return run_id


AUTO_DISCOVERY_AGENTS = ("discovery_dev", "discovery_biz")


async def enqueue_scheduled(
    factory: async_sessionmaker[AsyncSession], now: datetime | None = None
) -> int:
    """Queue this interval's automatic discovery runs. Safe to call often:
    the idempotency key allows one run per agent per interval per organization."""
    now = now or datetime.now(timezone.utc)
    queued = 0
    async with factory() as db:
        # Autopilot: once a day for every organization that switched it on.
        for org in (await db.execute(select(Organization).where(Organization.agents_paused.is_(False)))).scalars():
            if (org.autopilot or {}).get("enabled"):
                _, created = await enqueue(db, organization_id=org.id, agent="autopilot", inputs={},
                                           idempotency_key=f"autopilot:{now:%Y-%m-%d}")
                queued += created
        await db.commit()
    hours = settings.discovery_interval_hours
    if hours <= 0:
        return queued
    bucket = int(now.timestamp() // (hours * 3600))
    async with factory() as db:
        orgs = (
            await db.execute(select(Organization.id).where(Organization.agents_paused.is_(False)))
        ).scalars().all()
        for org_id in orgs:
            for agent in AUTO_DISCOVERY_AGENTS:
                _, created = await enqueue(
                    db,
                    organization_id=org_id,
                    agent=agent,
                    inputs={},
                    idempotency_key=f"auto:{agent}:{hours}h:{bucket}",
                )
                queued += created
        await db.commit()
    return queued
