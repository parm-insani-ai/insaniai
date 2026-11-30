"""Developments, companies, categories, evidence, opportunities.

Every query is scoped to the caller's organization. Operator edits are
recorded in the audit log.
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core.db import get_db
from insani_api.core.security import Principal, current_principal, require_writer
from insani_api.models import (
    AuditLog,
    Company,
    CompanyCapability,
    Development,
    Evidence,
    MarketplaceCategory,
    Opportunity,
    ProcurementRequirement,
    Source,
)
from insani_api.schemas.api import (
    CategoryOut,
    CompanyCreate,
    CompanyDetail,
    CompanyImport,
    CompanyOut,
    CompanyUpdate,
    DevelopmentCreate,
    DevelopmentOut,
    DevelopmentUpdate,
    EvidenceOut,
    ImportResult,
    OpportunityCreate,
    OpportunityOut,
    Page,
    TransitionRequest,
)
from insani_api.services import opportunity_state
from insani_api.schemas.agent_io import CompanyRecord, SourceRef
from insani_api.services import ingest_service, orchestrator, resolution_service
from insani_api.services.ingest_service import company_name_key, development_dedupe_key

router = APIRouter(prefix="/v1", tags=["Entities"])

Limit = Query(50, ge=1, le=200)
Offset = Query(0, ge=0)


async def _page(db: AsyncSession, stmt, limit: int, offset: int):
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.limit(limit).offset(offset))).scalars().all()
    return {"items": rows, "total": total}


def _audit(p: Principal, action: str, entity_type: str, entity_id, before=None, after=None):
    return AuditLog(
        organization_id=p.organization_id,
        actor_user_id=p.user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before_json=before or {},
        after_json=after or {},
    )


async def _owned(db: AsyncSession, model, entity_id: uuid.UUID, p: Principal):
    row = (
        await db.execute(
            select(model).where(model.id == entity_id, model.organization_id == p.organization_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return row


# ── Categories ──────────────────────────────────────────────────────
@router.get("/categories", response_model=list[CategoryOut])
async def list_categories(
    category_type: str | None = None,
    _: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(MarketplaceCategory).order_by(
        MarketplaceCategory.category_type, MarketplaceCategory.name
    )
    if category_type:
        stmt = stmt.where(MarketplaceCategory.category_type == category_type)
    return (await db.execute(stmt)).scalars().all()


# ── Developments ────────────────────────────────────────────────────
@router.get("/developments", response_model=Page[DevelopmentOut])
async def list_developments(
    q: str | None = Query(None, max_length=200),
    status_: str | None = Query(None, alias="status", max_length=32),
    min_value: int | None = Query(None, ge=0),
    has_location: bool | None = None,
    order: Literal["name", "value", "recent"] = "name",
    limit: int = Limit,
    offset: int = Offset,
    p: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Development).where(Development.organization_id == p.organization_id)
    if min_value is not None:
        stmt = stmt.where(Development.estimated_project_value_high >= min_value)
    if has_location:
        stmt = stmt.where(Development.latitude.is_not(None), Development.longitude.is_not(None))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Development.name.ilike(like), Development.address.ilike(like)))
    if status_:
        stmt = stmt.where(Development.status == status_)
    ordering = {
        "name": (Development.name, Development.id),
        "value": (Development.estimated_project_value_high.desc().nulls_last(), Development.id),
        "recent": (Development.created_at.desc(), Development.id),
    }[order]
    return await _page(db, stmt.order_by(*ordering), limit, offset)


@router.post("/developments", response_model=DevelopmentOut, status_code=201)
async def create_development(
    body: DevelopmentCreate,
    p: Principal = Depends(require_writer),
    db: AsyncSession = Depends(get_db),
):
    key = development_dedupe_key(body.name, body.address)
    dup = (
        await db.execute(
            select(Development.id).where(
                Development.organization_id == p.organization_id, Development.dedupe_key == key
            )
        )
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "A development with this address or name exists")
    # Operator-entered records have no source, so they start as `inferred`.
    dev = Development(organization_id=p.organization_id, dedupe_key=key, **body.model_dump())
    db.add(dev)
    await db.flush()
    db.add(_audit(p, "development.created", "development", dev.id, after=body.model_dump()))
    await db.refresh(dev)
    return dev


@router.get("/developments/{dev_id}", response_model=DevelopmentOut)
async def get_development(
    dev_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
):
    return await _owned(db, Development, dev_id, p)


@router.patch("/developments/{dev_id}", response_model=DevelopmentOut)
async def update_development(
    dev_id: uuid.UUID,
    body: DevelopmentUpdate,
    p: Principal = Depends(require_writer),
    db: AsyncSession = Depends(get_db),
):
    dev = await _owned(db, Development, dev_id, p)
    changes = body.model_dump(exclude_unset=True)
    before = {k: getattr(dev, k) for k in changes}
    for k, v in changes.items():
        setattr(dev, k, v)
    db.add(_audit(p, "development.updated", "development", dev.id, before=before, after=changes))
    await db.flush()
    await db.refresh(dev)
    return dev


# ── Companies ───────────────────────────────────────────────────────
@router.get("/companies", response_model=Page[CompanyOut])
async def list_companies(
    q: str | None = Query(None, max_length=200),
    participation_status: str | None = Query(None, max_length=32),
    research_status: str | None = Query(None, max_length=32, description="researched | no_match | error | none"),
    trade: str | None = Query(None, max_length=100, description="Trade category slug"),
    limit: int = Limit,
    offset: int = Offset,
    p: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Company).where(Company.organization_id == p.organization_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Company.legal_name.ilike(like), Company.operating_name.ilike(like)))
    if participation_status:
        stmt = stmt.where(Company.participation_status == participation_status)
    if research_status:
        stmt = stmt.where(Company.research_status == ("" if research_status == "none" else research_status))
    if trade:
        stmt = stmt.where(
            Company.id.in_(
                select(CompanyCapability.company_id)
                .join(MarketplaceCategory, MarketplaceCategory.id == CompanyCapability.category_id)
                .where(MarketplaceCategory.category_type == "trade", MarketplaceCategory.slug == trade)
            )
        )
    return await _page(db, stmt.order_by(Company.legal_name), limit, offset)


@router.post("/companies", response_model=CompanyOut, status_code=201)
async def create_company(
    body: CompanyCreate, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
):
    dup = (
        await db.execute(
            select(Company.id).where(
                Company.organization_id == p.organization_id,
                Company.name_key == company_name_key(body.legal_name),
            )
        )
    ).first()
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "A company with this legal name exists")
    company = Company(
        organization_id=p.organization_id,
        name_key=company_name_key(body.legal_name),
        **body.model_dump(),
    )
    db.add(company)
    await db.flush()
    db.add(_audit(p, "company.created", "company", company.id, after=body.model_dump()))
    await db.refresh(company)
    return company


@router.post("/companies/import", response_model=ImportResult)
async def import_companies(
    body: CompanyImport, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
):
    """Bulk-load an operator's company list. Same identity rules as discovery."""
    # A list with a citable source is `reported`; without one it is only `inferred`.
    confidence = "reported" if body.source_url else "inferred"
    sources = [SourceRef(url=body.source_url, publisher=body.publisher or None)] if body.source_url else []
    known = {
        c.slug: c.slug
        for c in (
            await db.execute(
                select(MarketplaceCategory).where(MarketplaceCategory.category_type == "trade")
            )
        ).scalars()
    }
    by_name = {
        c.name.lower(): c.slug
        for c in (
            await db.execute(
                select(MarketplaceCategory).where(MarketplaceCategory.category_type == "trade")
            )
        ).scalars()
    }
    created = updated = 0
    unknown: set[str] = set()
    for row in body.rows:
        trades = []
        for raw in row.trades:
            t = raw.strip().lower()
            slug = known.get(t.replace(" ", "_")) or by_name.get(t)
            if slug:
                trades.append(slug)
            elif t:
                unknown.add(raw.strip()[:100])
        data = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in row.model_dump().items()}
        record = CompanyRecord(**{**data, "trades": trades}, confidence=confidence, sources=sources)
        _, was_created = await ingest_service.upsert_company(db, p.organization_id, record)
        created += was_created
        updated += not was_created
    flagged = await resolution_service.scan(db, p.organization_id)
    db.add(
        _audit(
            p, "company.imported", "organization", p.organization_id,
            after={"rows": len(body.rows), "created": created, "source_url": body.source_url},
        )
    )
    return ImportResult(
        created=created,
        updated=updated,
        confidence=confidence,
        unknown_trades=sorted(unknown),
        duplicates_flagged=flagged,
    )


@router.get("/companies/{company_id}", response_model=CompanyDetail)
async def get_company(
    company_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
):
    company = await _owned(db, Company, company_id, p)
    caps = (
        await db.execute(
            select(MarketplaceCategory)
            .join(CompanyCapability, CompanyCapability.category_id == MarketplaceCategory.id)
            .where(CompanyCapability.company_id == company.id)
            .order_by(MarketplaceCategory.name)
        )
    ).scalars().all()
    # Built from CompanyOut so the lazy `capabilities` relationship is not touched.
    base = CompanyOut.model_validate(company).model_dump()
    return CompanyDetail(**base, capabilities=[CategoryOut.model_validate(c) for c in caps])


@router.post("/companies/{company_id}/research", status_code=202)
async def research_company(
    company_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
) -> dict[str, str]:
    """Queue web research for one company (also refreshes one already researched)."""
    company = await _owned(db, Company, company_id, p)
    run, _ = await orchestrator.enqueue(
        db,
        organization_id=p.organization_id,
        agent="research_companies",
        inputs={"company_ids": [str(company.id)]},
        actor_user_id=p.user_id,
    )
    return {"agent_run_id": str(run.id)}


@router.patch("/companies/{company_id}", response_model=CompanyOut)
async def update_company(
    company_id: uuid.UUID,
    body: CompanyUpdate,
    p: Principal = Depends(require_writer),
    db: AsyncSession = Depends(get_db),
):
    company = await _owned(db, Company, company_id, p)
    changes = body.model_dump(exclude_unset=True)
    before = {k: getattr(company, k) for k in changes}
    for k, v in changes.items():
        setattr(company, k, v)
    db.add(_audit(p, "company.updated", "company", company.id, before=before, after=changes))
    await db.flush()
    await db.refresh(company)
    return company


# ── Evidence ────────────────────────────────────────────────────────
_EVIDENCE_MODELS = {"development": Development, "company": Company}


@router.get("/evidence", response_model=list[EvidenceOut])
async def list_evidence(
    entity_type: str = Query(max_length=64),
    entity_id: uuid.UUID = Query(),
    p: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
):
    model = _EVIDENCE_MODELS.get(entity_type)
    if model is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unsupported entity_type")
    await _owned(db, model, entity_id, p)  # tenant check on the parent entity
    rows = (
        await db.execute(
            select(Evidence, Source)
            .join(Source, Source.id == Evidence.source_id)
            .where(Evidence.entity_type == entity_type, Evidence.entity_id == entity_id)
            .order_by(Evidence.field_name)
        )
    ).all()
    return [
        EvidenceOut(
            field_name=e.field_name,
            extracted_value=e.extracted_value,
            confidence=e.confidence,
            source_url=s.url,
            publisher=s.publisher,
            extracted_at=e.extracted_at,
        )
        for e, s in rows
    ]


# ── Opportunities ───────────────────────────────────────────────────
@router.get("/opportunities", response_model=Page[OpportunityOut])
async def list_opportunities(
    stage: str | None = Query(None, max_length=64),
    limit: int = Limit,
    offset: int = Offset,
    p: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Opportunity).where(Opportunity.organization_id == p.organization_id)
    if stage:
        stmt = stmt.where(Opportunity.stage == stage)
    return await _page(db, stmt.order_by(Opportunity.created_at.desc()), limit, offset)


@router.post("/opportunities", response_model=OpportunityOut, status_code=201)
async def create_opportunity(
    body: OpportunityCreate,
    p: Principal = Depends(require_writer),
    db: AsyncSession = Depends(get_db),
):
    dev = await _owned(db, Development, body.development_id, p)
    category = (
        await db.execute(
            select(MarketplaceCategory).where(
                MarketplaceCategory.category_type == body.category_type,
                MarketplaceCategory.slug == body.category_slug,
            )
        )
    ).scalar_one_or_none()
    if category is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown category")
    # An operator-created requirement is an inference until a buyer confirms it.
    requirement = ProcurementRequirement(
        development_id=dev.id,
        marketplace_category_id=category.id,
        title=body.title,
        description=body.description,
    )
    db.add(requirement)
    await db.flush()
    opp = Opportunity(
        organization_id=p.organization_id, requirement_id=requirement.id, title=body.title
    )
    db.add(opp)
    await db.flush()
    db.add(_audit(p, "opportunity.created", "opportunity", opp.id, after={"title": body.title}))
    await db.refresh(opp)
    return opp


@router.get("/opportunities/{opp_id}", response_model=OpportunityOut)
async def get_opportunity(
    opp_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
):
    return await _owned(db, Opportunity, opp_id, p)


@router.post("/opportunities/{opp_id}/transition", response_model=OpportunityOut)
async def transition_opportunity(
    opp_id: uuid.UUID,
    body: TransitionRequest,
    p: Principal = Depends(require_writer),
    db: AsyncSession = Depends(get_db),
):
    opp = await _owned(db, Opportunity, opp_id, p)
    try:
        await opportunity_state.transition(
            db, opp, body.to_stage, actor_user_id=p.user_id, note=body.note
        )
    except (opportunity_state.InvalidTransition, opportunity_state.PrerequisiteNotMet) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    await db.flush()
    await db.refresh(opp)
    return opp
