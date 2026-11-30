"""Agent runs, approvals, emergency stop, and the overview counters."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.adapters.discovery import hrm_permits, ns_tenders
from insani_api.core.config import settings
from insani_api.core.db import get_db
from insani_api.core.security import (
    Principal,
    current_principal,
    require_admin,
    require_approver,
    require_writer,
)
from insani_api.models import (
    AgentRun,
    AgentRunStatus,
    ApprovalRequest,
    ApprovalStatus,
    AuditLog,
    Company,
    CompanyStatus,
    Development,
    DuplicateCandidate,
    Evidence,
    Opportunity,
    Organization,
    Source,
)
from insani_api.schemas.api import (
    AgentInfo,
    AgentRunCreate,
    AgentRunOut,
    ApprovalDecision,
    ApprovalOut,
    OverviewOut,
    Page,
)
from insani_api.services import action_executor, approval_service, orchestrator

router = APIRouter(prefix="/v1", tags=["Operations"])


async def _count(db: AsyncSession, model, org_id, *where) -> int:
    stmt = select(func.count(model.id)).where(model.organization_id == org_id, *where)
    return (await db.execute(stmt)).scalar_one()


async def _attributions(db: AsyncSession, org_id) -> list[dict[str, str]]:
    """Licence lines owed for the open data this organization holds."""
    out = []
    if await _count(db, Development, org_id, Development.dedupe_key.like("hrm-%")):
        out.append({"text": hrm_permits.ATTRIBUTION, "url": hrm_permits.LICENCE_URL})
    from_ns = (
        await db.execute(
            select(Company.id)
            .join(Evidence, (Evidence.entity_id == Company.id) & (Evidence.entity_type == "company"))
            .join(Source, Source.id == Evidence.source_id)
            .where(Company.organization_id == org_id, Source.url.like("https://data.novascotia.ca/%"))
            .limit(1)
        )
    ).first()
    if from_ns:
        out.append({"text": ns_tenders.ATTRIBUTION, "url": ns_tenders.LICENCE_URL})
    return out


@router.get("/overview", response_model=OverviewOut)
async def overview(p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)):
    org = (await db.execute(select(Organization).where(Organization.id == p.organization_id))).scalar_one()
    o = p.organization_id
    return OverviewOut(
        developments=await _count(db, Development, o),
        companies=await _count(db, Company, o),
        active_participants=await _count(
            db, Company, o, Company.participation_status == CompanyStatus.ACTIVE_PARTICIPANT.value
        ),
        opportunities=await _count(db, Opportunity, o),
        pending_approvals=await _count(
            db, ApprovalRequest, o, ApprovalRequest.status == ApprovalStatus.PENDING.value
        ),
        agent_runs_queued=await _count(db, AgentRun, o, AgentRun.status == AgentRunStatus.QUEUED.value),
        agent_runs_failed=await _count(db, AgentRun, o, AgentRun.status == AgentRunStatus.FAILED.value),
        agents_paused=org.agents_paused,
        companies_researched=await _count(db, Company, o, Company.research_status == "researched"),
        research_configured=bool(settings.anthropic_api_key),
        research_model=settings.anthropic_model_research,
        pending_duplicates=await _count(
            db, DuplicateCandidate, o, DuplicateCandidate.status == "pending"
        ),
        has_mock_data=bool(
            await _count(db, Development, o, Development.name.like("MOCK%"))
            or await _count(db, Company, o, Company.legal_name.like("MOCK%"))
        ),
        development_source=settings.development_source,
        business_source=settings.business_source,
        attributions=await _attributions(db, o),
    )


# ── Agents ──────────────────────────────────────────────────────────
@router.get("/agents", response_model=list[AgentInfo])
async def list_agents(p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)):
    out = []
    for name, agent in orchestrator.AGENTS.items():
        last = (
            await db.execute(
                select(AgentRun)
                .where(AgentRun.organization_id == p.organization_id, AgentRun.agent == name)
                .order_by(AgentRun.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        out.append(
            AgentInfo(
                name=name,
                description=orchestrator.AGENT_DESCRIPTIONS.get(name, ""),
                tools=agent.tools,
                queued=await _count(
                    db, AgentRun, p.organization_id,
                    AgentRun.agent == name, AgentRun.status == AgentRunStatus.QUEUED.value,
                ),
                running=await _count(
                    db, AgentRun, p.organization_id,
                    AgentRun.agent == name, AgentRun.status == AgentRunStatus.RUNNING.value,
                ),
                last_status=last.status if last else None,
                last_run_at=last.created_at if last else None,
            )
        )
    return out


@router.post("/agents/pause", status_code=204)
async def pause_agents(p: Principal = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    await _set_paused(db, p, True)


@router.post("/agents/resume", status_code=204)
async def resume_agents(p: Principal = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    await _set_paused(db, p, False)


async def _set_paused(db: AsyncSession, p: Principal, paused: bool) -> None:
    org = (await db.execute(select(Organization).where(Organization.id == p.organization_id))).scalar_one()
    org.agents_paused = paused
    db.add(
        AuditLog(
            organization_id=p.organization_id,
            actor_user_id=p.user_id,
            action="agents.paused" if paused else "agents.resumed",
            entity_type="organization",
            entity_id=org.id,
        )
    )


@router.get("/agent-runs", response_model=Page[AgentRunOut])
async def list_runs(
    agent: str | None = Query(None, max_length=64),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(AgentRun).where(AgentRun.organization_id == p.organization_id)
    if agent:
        stmt = stmt.where(AgentRun.agent == agent)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await db.execute(stmt.order_by(AgentRun.created_at.desc()).limit(limit).offset(offset))
    ).scalars().all()
    return {"items": rows, "total": total}


@router.post("/agent-runs", response_model=AgentRunOut, status_code=202)
async def queue_run(
    body: AgentRunCreate, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
):
    try:
        run, _ = await orchestrator.enqueue(
            db,
            organization_id=p.organization_id,
            agent=body.agent,
            inputs=body.inputs,
            idempotency_key=body.idempotency_key,
            actor_user_id=p.user_id,
        )
    except KeyError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown agent")
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Invalid inputs: {exc}")
    await db.refresh(run)
    return run


@router.get("/agent-runs/{run_id}", response_model=AgentRunOut)
async def get_run(
    run_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
):
    run = (
        await db.execute(
            select(AgentRun).where(AgentRun.id == run_id, AgentRun.organization_id == p.organization_id)
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return run


# ── Approvals ───────────────────────────────────────────────────────
@router.get("/approvals", response_model=Page[ApprovalOut])
async def list_approvals(
    status_: str | None = Query(None, alias="status", max_length=32),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(ApprovalRequest).where(ApprovalRequest.organization_id == p.organization_id)
    if status_:
        stmt = stmt.where(ApprovalRequest.status == status_)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await db.execute(stmt.order_by(ApprovalRequest.created_at.desc()).limit(limit).offset(offset))
    ).scalars().all()
    return {"items": rows, "total": total}


async def _owned_approval(db: AsyncSession, approval_id: uuid.UUID, p: Principal) -> ApprovalRequest:
    req = (
        await db.execute(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.id == approval_id,
                ApprovalRequest.organization_id == p.organization_id,
            )
            .with_for_update()  # two operators cannot decide the same request
        )
    ).scalar_one_or_none()
    if req is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return req


@router.post("/approvals/{approval_id}/approve", response_model=ApprovalOut)
async def approve(
    approval_id: uuid.UUID,
    body: ApprovalDecision,
    p: Principal = Depends(require_approver),
    db: AsyncSession = Depends(get_db),
):
    req = await _owned_approval(db, approval_id, p)
    try:
        action_executor.check_executable(req.category)  # refuse before approving
        await approval_service.approve(db, req.id, user_id=p.user_id, note=body.note)
        await action_executor.execute(db, req)
    except (action_executor.NoHandler, action_executor.ExternalActionsDisabled) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    except action_executor.ActionRefused as exc:
        # Raised before anything was sent; the rollback leaves the request pending.
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    except approval_service.ApprovalExpired as exc:
        await db.commit()  # persist the `expired` status
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    except approval_service.ApprovalAlreadyResolved as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    await db.flush()
    await db.refresh(req)
    return req


@router.post("/approvals/{approval_id}/reject", response_model=ApprovalOut)
async def reject(
    approval_id: uuid.UUID,
    body: ApprovalDecision,
    p: Principal = Depends(require_approver),
    db: AsyncSession = Depends(get_db),
):
    req = await _owned_approval(db, approval_id, p)
    try:
        await approval_service.reject(db, req.id, user_id=p.user_id, note=body.note)
        await action_executor.on_rejected(db, req)
    except approval_service.ApprovalExpired as exc:
        await db.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    except approval_service.ApprovalAlreadyResolved as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    await db.flush()
    await db.refresh(req)
    return req
