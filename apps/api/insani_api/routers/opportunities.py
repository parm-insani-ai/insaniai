"""Opportunity command centre: list, board counts, detail with ranked matches, weights."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core.db import get_db
from insani_api.core.security import Principal, current_principal, require_admin, require_writer
from insani_api.models import (
    AuditLog,
    Company,
    CompanyCapability,
    Development,
    DuplicateCandidate,
    Evidence,
    MarketplaceCategory,
    Opportunity,
    OpportunityMatch,
    OpportunityStage,
    Organization,
    ProcurementRequirement,
)
from insani_api.schemas.api import (
    MatchOut,
    MergeExactResult,
    OpportunityDetail,
    OpportunityRow,
    Page,
    StageCount,
    TradeMarket,
    WeightsOut,
    WeightsUpdate,
)
from insani_api.services import matching_service, opportunity_state, orchestrator, resolution_service

router = APIRouter(prefix="/v1", tags=["Opportunities"])


def _base(p: Principal):
    return (
        select(Opportunity, ProcurementRequirement, Development, MarketplaceCategory)
        .join(ProcurementRequirement, ProcurementRequirement.id == Opportunity.requirement_id)
        .join(Development, Development.id == ProcurementRequirement.development_id)
        .join(MarketplaceCategory, MarketplaceCategory.id == ProcurementRequirement.marketplace_category_id)
        .where(Opportunity.organization_id == p.organization_id)
    )


async def _rows(db: AsyncSession, records) -> list[OpportunityRow]:
    ids = [opp.id for opp, *_ in records]
    counts = dict(
        (await db.execute(
            select(OpportunityMatch.opportunity_id, func.count())
            .where(OpportunityMatch.opportunity_id.in_(ids))
            .group_by(OpportunityMatch.opportunity_id)
        )).all()
    ) if ids else {}
    top: dict[uuid.UUID, tuple] = {}
    if ids:
        for opp_id, name, value in await db.execute(
            select(OpportunityMatch.opportunity_id, Company.legal_name, OpportunityMatch.score)
            .join(Company, Company.id == OpportunityMatch.company_id)
            .where(OpportunityMatch.opportunity_id.in_(ids))
            .order_by(OpportunityMatch.opportunity_id, OpportunityMatch.score.desc(), Company.legal_name)
        ):
            top.setdefault(opp_id, (name, value))
    return [
        OpportunityRow(
            **{c.name: getattr(opp, c.name) for c in Opportunity.__table__.columns if c.name != "organization_id"},
            development_id=dev.id, development_name=dev.name, trade_slug=cat.slug, trade_name=cat.name,
            marketplace=cat.category_type,
            requirement_tier=req.requirement_tier, estimated_value_low=req.estimated_value_low,
            estimated_value_high=req.estimated_value_high, match_count=counts.get(opp.id, 0),
            top_match_name=top.get(opp.id, (None, None))[0], top_match_score=top.get(opp.id, (None, None))[1],
        )
        for opp, req, dev, cat in records
    ]


@router.get("/opportunities", response_model=Page[OpportunityRow])
async def list_opportunities(
    stage: str | None = Query(None, max_length=64),
    trade: str | None = Query(None, max_length=100),
    marketplace: Literal["trade", "material", "equipment"] | None = None,
    development_id: uuid.UUID | None = None,
    q: str | None = Query(None, max_length=200),
    order: Literal["value", "recent"] = "value",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
):
    stmt = _base(p)
    if stage:
        stmt = stmt.where(Opportunity.stage == stage)
    if trade:
        stmt = stmt.where(MarketplaceCategory.slug == trade)
    if marketplace:
        stmt = stmt.where(MarketplaceCategory.category_type == marketplace)
    if development_id:
        stmt = stmt.where(Development.id == development_id)
    if q:
        stmt = stmt.where(Opportunity.title.ilike(f"%{q}%"))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    ordering = (
        (ProcurementRequirement.estimated_value_high.desc().nulls_last(), Opportunity.id)
        if order == "value" else (Opportunity.created_at.desc(), Opportunity.id)
    )
    records = (await db.execute(stmt.order_by(*ordering).limit(limit).offset(offset))).all()
    return {"items": await _rows(db, records), "total": total}


@router.get("/opportunity-stages", response_model=list[StageCount])
async def stage_counts(
    trade: str | None = Query(None, max_length=100),
    marketplace: Literal["trade", "material", "equipment"] | None = None,
    p: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
):
    stmt = _base(p).with_only_columns(Opportunity.stage, func.count()).group_by(Opportunity.stage)
    if trade:
        stmt = stmt.where(MarketplaceCategory.slug == trade)
    if marketplace:
        stmt = stmt.where(MarketplaceCategory.category_type == marketplace)
    counts = dict((await db.execute(stmt)).all())
    return [StageCount(stage=s.value, count=counts.get(s.value, 0)) for s in OpportunityStage]


@router.get("/opportunities/{opp_id}/detail", response_model=OpportunityDetail)
async def opportunity_detail(
    opp_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
):
    record = (await db.execute(_base(p).where(Opportunity.id == opp_id))).first()
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    opp, req, dev, _ = record
    row = (await _rows(db, [record]))[0]
    matches = (
        await db.execute(
            select(OpportunityMatch, Company)
            .join(Company, Company.id == OpportunityMatch.company_id)
            .where(OpportunityMatch.opportunity_id == opp.id, Company.organization_id == p.organization_id)
            .order_by(OpportunityMatch.score.desc(), OpportunityMatch.evidence_completeness.desc(), Company.legal_name)
        )
    ).all()
    org = (await db.execute(select(Organization).where(Organization.id == p.organization_id))).scalar_one()
    return OpportunityDetail(
        **row.model_dump(),
        requirement_description=req.description or "",
        development_address=dev.address or "",
        development_status=dev.status,
        matches=[
            MatchOut(
                company_id=c.id, company_name=c.legal_name, city=c.city or "", research_status=c.research_status,
                score=m.score, evidence_completeness=m.evidence_completeness, explanation=m.explanation,
                features=m.features_json or {}, missing=m.missing_qualifications_json or [],
                risk_flags=m.risk_flags_json or [], recommended_next_action=m.recommended_next_action or "",
            )
            for m, c in matches
        ],
        weights=matching_service.effective_weights(org.matching_weights),
        factor_labels=matching_service.FACTOR_LABELS,
        allowed_next_stages=sorted(opportunity_state.next_stages(opp.stage)),
    )


@router.get("/market/trades", response_model=list[TradeMarket])
async def market_by_trade(p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)):
    """Demand (inferred packages) against supply (known companies), per category in every marketplace."""
    demand = {
        cat_id: (n, low or 0, high or 0)
        for cat_id, n, low, high in await db.execute(
            _base(p)
            .with_only_columns(
                MarketplaceCategory.id, func.count(),
                func.sum(ProcurementRequirement.estimated_value_low),
                func.sum(ProcurementRequirement.estimated_value_high),
            )
            .where(Opportunity.stage.not_in(("on_hold", "disqualified", "lost", "cancelled", "expired")))
            .group_by(MarketplaceCategory.id)
        )
    }
    supply = {
        cat_id: (n, researched)
        for cat_id, n, researched in await db.execute(
            select(
                CompanyCapability.category_id, func.count(),
                func.count().filter(Company.research_status == "researched"),
            )
            .join(Company, Company.id == CompanyCapability.company_id)
            .where(Company.organization_id == p.organization_id,
                   Company.participation_status.not_in(matching_service.EXCLUDED_STATUSES))
            .group_by(CompanyCapability.category_id)
        )
    }
    cats = (await db.execute(select(MarketplaceCategory).order_by(MarketplaceCategory.name))).scalars().all()
    rows = [
        TradeMarket(
            marketplace=c.category_type, trade_slug=c.slug, trade_name=c.name,
            opportunities=demand.get(c.id, (0, 0, 0))[0],
            estimated_value_low=demand.get(c.id, (0, 0, 0))[1], estimated_value_high=demand.get(c.id, (0, 0, 0))[2],
            companies=supply.get(c.id, (0, 0))[0], companies_researched=supply.get(c.id, (0, 0))[1],
        )
        for c in cats
    ]
    order = {"trade": 0, "material": 1, "equipment": 2}
    return sorted(rows, key=lambda r: (order.get(r.marketplace, 9), -r.estimated_value_high, -r.opportunities, r.trade_name))


async def _enqueue(db: AsyncSession, p: Principal, agent: str, inputs: dict) -> dict[str, str]:
    run, _ = await orchestrator.enqueue(
        db, organization_id=p.organization_id, agent=agent, inputs=inputs, actor_user_id=p.user_id
    )
    return {"agent_run_id": str(run.id)}


@router.post("/opportunities/{opp_id}/match", status_code=202)
async def rematch_opportunity(
    opp_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
) -> dict[str, str]:
    if (await db.execute(_base(p).where(Opportunity.id == opp_id))).first() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return await _enqueue(db, p, "opportunity_matching", {"opportunity_ids": [str(opp_id)]})


@router.post("/developments/{dev_id}/opportunities", status_code=202)
async def generate_for_development(
    dev_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
) -> dict[str, str]:
    owned = (
        await db.execute(
            select(Development.id).where(Development.id == dev_id, Development.organization_id == p.organization_id)
        )
    ).scalar_one_or_none()
    if owned is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return await _enqueue(db, p, "market_intelligence", {"development_ids": [str(dev_id)]})


# ── Matching weights ────────────────────────────────────────────────
def _weights(org: Organization) -> WeightsOut:
    return WeightsOut(
        weights=matching_service.effective_weights(org.matching_weights),
        defaults={k: float(v) for k, v in matching_service.DEFAULT_WEIGHTS.items()},
        labels=matching_service.FACTOR_LABELS,
    )


@router.get("/settings/matching-weights", response_model=WeightsOut)
async def get_weights(p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)):
    return _weights((await db.execute(select(Organization).where(Organization.id == p.organization_id))).scalar_one())


@router.put("/settings/matching-weights", response_model=WeightsOut)
async def set_weights(
    body: WeightsUpdate, p: Principal = Depends(require_admin), db: AsyncSession = Depends(get_db)
):
    unknown = set(body.weights) - set(matching_service.DEFAULT_WEIGHTS)
    if unknown or any(not 0 <= v <= 100 for v in body.weights.values()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Weights must be 0–100 for the known factors")
    if body.weights and sum(matching_service.effective_weights(body.weights).values()) <= 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "At least one weight must be above zero")
    org = (await db.execute(select(Organization).where(Organization.id == p.organization_id))).scalar_one()
    before = dict(org.matching_weights or {})
    org.matching_weights = dict(body.weights)
    db.add(
        AuditLog(
            organization_id=p.organization_id, actor_user_id=p.user_id, action="matching_weights.updated",
            entity_type="organization", entity_id=org.id, before_json=before, after_json=dict(body.weights),
        )
    )
    await db.flush()
    return _weights(org)


# ── Bulk duplicate resolution ───────────────────────────────────────
@router.post("/duplicates/merge-exact", response_model=MergeExactResult)
async def merge_exact_company_duplicates(
    p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
):
    """Merge company pairs whose distinctive names are identical (score 1.0).

    Only companies: two project records at one address can be separate
    buildings, so those are always decided one by one. The record with more
    evidence is kept.
    """
    candidates = (
        await db.execute(
            select(DuplicateCandidate)
            .where(
                DuplicateCandidate.organization_id == p.organization_id,
                DuplicateCandidate.entity_type == "company",
                DuplicateCandidate.status == "pending",
                DuplicateCandidate.reason == "Similar name",
                DuplicateCandidate.score >= 1,
            )
            .order_by(DuplicateCandidate.id)
            .with_for_update()
        )
    ).scalars().all()
    merged = skipped = 0
    for cand in candidates:
        current = (
            await db.execute(select(DuplicateCandidate.status).where(DuplicateCandidate.id == cand.id))
        ).scalar_one_or_none()
        if current != "pending":  # an earlier merge in this loop removed one of its records
            continue
        evidence = dict(
            (await db.execute(
                select(Evidence.entity_id, func.count())
                .where(Evidence.entity_type == "company",
                       Evidence.entity_id.in_([cand.entity_a_id, cand.entity_b_id]))
                .group_by(Evidence.entity_id)
            )).all()
        )
        keep = max((cand.entity_a_id, cand.entity_b_id), key=lambda i: (evidence.get(i, 0), str(i)))
        try:
            async with db.begin_nested():
                await resolution_service.merge(db, cand, keep, p.user_id)
            merged += 1
        except resolution_service.MergeConflict:
            skipped += 1
    return MergeExactResult(merged=merged, skipped=skipped)
