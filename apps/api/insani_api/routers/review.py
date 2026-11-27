"""Possible-duplicate review: list, merge, dismiss."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core.db import get_db
from insani_api.core.security import Principal, current_principal, require_writer
from insani_api.models import Company, Development, DuplicateCandidate, Evidence
from insani_api.schemas.api import DuplicateOut, DuplicateSide, MergeRequest, Page
from insani_api.services import resolution_service

router = APIRouter(prefix="/v1", tags=["Review"])


_KINDS = {
    "hrm-permit": "Building permit", "hrm-planning": "Planning application",
    "hrm-subdivision": "Subdivision", "hrm-landuse": "Land use approval",
}


def _side(entity_type: str, row, evidence_count: int) -> DuplicateSide:
    if entity_type == "development":
        value = row.estimated_project_value_high
        detail = " · ".join(
            x for x in [
                f"{_KINDS.get(row.dedupe_key.split(':')[0], 'Record')} {row.dedupe_key.split(':', 1)[1].upper()}"
                if row.dedupe_key.startswith("hrm-") else "",
                row.planning_application_status,
                row.address or "No address", row.building_permit_status,
                f"${value:,.0f}" if value is not None else "",
            ] if x
        )
        return DuplicateSide(id=row.id, name=row.name, detail=detail, confidence=row.confidence,
                             evidence_count=evidence_count, created_at=row.created_at)
    detail = " · ".join(x for x in [row.city, row.website, row.public_phone] if x) or "No details"
    return DuplicateSide(id=row.id, name=row.legal_name, detail=detail,
                         confidence=row.verification_status, evidence_count=evidence_count,
                         created_at=row.created_at)


@router.get("/duplicates", response_model=Page[DuplicateOut])
async def list_duplicates(
    status_: str = Query("pending", alias="status", max_length=16),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(DuplicateCandidate).where(
        DuplicateCandidate.organization_id == p.organization_id,
        DuplicateCandidate.status == status_,
    )
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    candidates = (
        await db.execute(
            stmt.order_by(DuplicateCandidate.score.desc(), DuplicateCandidate.id).limit(limit).offset(offset)
        )
    ).scalars().all()

    items = []
    for entity_type, model in resolution_service.MODELS.items():
        group = [c for c in candidates if c.entity_type == entity_type]
        ids = {i for c in group for i in (c.entity_a_id, c.entity_b_id)}
        if not ids:
            continue
        rows = {
            r.id: r
            for r in (
                await db.execute(
                    select(model).where(model.id.in_(ids), model.organization_id == p.organization_id)
                )
            ).scalars()
        }
        counts = dict(
            (await db.execute(
                select(Evidence.entity_id, func.count())
                .where(Evidence.entity_type == entity_type, Evidence.entity_id.in_(ids))
                .group_by(Evidence.entity_id)
            )).all()
        )
        for c in group:
            a, b = rows.get(c.entity_a_id), rows.get(c.entity_b_id)
            if a is None or b is None:
                continue  # one side was merged elsewhere after this pair was resolved
            items.append(
                DuplicateOut(
                    id=c.id, entity_type=entity_type, score=c.score, reason=c.reason, status=c.status,
                    a=_side(entity_type, a, counts.get(a.id, 0)),
                    b=_side(entity_type, b, counts.get(b.id, 0)),
                )
            )
    items.sort(key=lambda d: (-d.score, str(d.id)))
    return {"items": items, "total": total}


async def _owned(db: AsyncSession, candidate_id: uuid.UUID, p: Principal) -> DuplicateCandidate:
    c = (
        await db.execute(
            select(DuplicateCandidate)
            .where(
                DuplicateCandidate.id == candidate_id,
                DuplicateCandidate.organization_id == p.organization_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return c


@router.post("/duplicates/{candidate_id}/merge", status_code=204)
async def merge_duplicate(
    candidate_id: uuid.UUID,
    body: MergeRequest,
    p: Principal = Depends(require_writer),
    db: AsyncSession = Depends(get_db),
):
    c = await _owned(db, candidate_id, p)
    try:
        await resolution_service.merge(db, c, body.keep, p.user_id)
    except resolution_service.MergeConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))


@router.post("/duplicates/{candidate_id}/dismiss", status_code=204)
async def dismiss_duplicate(
    candidate_id: uuid.UUID,
    p: Principal = Depends(require_writer),
    db: AsyncSession = Depends(get_db),
):
    c = await _owned(db, candidate_id, p)
    try:
        await resolution_service.dismiss(db, c, p.user_id)
    except resolution_service.MergeConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
