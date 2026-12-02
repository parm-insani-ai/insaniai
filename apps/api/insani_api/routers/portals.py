"""Today's actions, autopilot settings, and the private supplier and project pages."""

import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core.config import settings
from insani_api.core.db import get_db
from insani_api.core.security import Principal, current_principal, require_admin, require_writer
from insani_api.models import AuditLog, Company, CompanyInterest, Development, Opportunity, Organization
from insani_api.routers.auth import limiter
from insani_api.services import orchestrator, portal_service, today_service
from insani_api.services import procurement_service as ps

router = APIRouter(prefix="/v1", tags=["Proactive"])
public = APIRouter(prefix="/v1/public/portal", tags=["Public links"])


class AutopilotSettings(BaseModel):
    enabled: bool = False
    research_dollars_per_day: float = Field(default=0, ge=0, le=settings.research_max_dollars_per_run)
    min_project_value: int = Field(default=20_000_000, ge=0, le=10_000_000_000)


class BriefRequest(BaseModel):
    buyer_company_id: uuid.UUID


class SupplierAnswer(BaseModel):
    token: str = Field(min_length=20, max_length=1000)
    name: str = Field(min_length=2, max_length=255)
    interests: dict[uuid.UUID, Literal["interested", "not_interested"]] = Field(default_factory=dict, max_length=100)
    # None = the company did not touch its profile; a list (even empty) replaces what we hold.
    category_ids: Optional[list[uuid.UUID]] = Field(default=None, max_length=60)
    email: Optional[EmailStr] = None
    may_email: bool = False


class ProjectAnswer(BaseModel):
    token: str = Field(min_length=20, max_length=1000)
    name: str = Field(min_length=2, max_length=255)
    answers: dict[uuid.UUID, Literal["authorized", "need_only", "not_needed"]] = Field(min_length=1, max_length=100)
    note: str = Field(default="", max_length=4000)


def _forbidden(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, str(exc))


# ── Operator ────────────────────────────────────────────────────────
@router.get("/today")
async def today(p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> dict:
    """What to do next, most valuable first."""
    org = (await db.execute(select(Organization).where(Organization.id == p.organization_id))).scalar_one()
    return {"actions": await today_service.build(db, p.organization_id),
            "autopilot": {**orchestrator.AUTOPILOT_DEFAULTS, **(org.autopilot or {})},
            "links_work_for_outsiders": portal_service.web_is_public()}


@router.get("/settings/autopilot", response_model=AutopilotSettings)
async def get_autopilot(p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)):
    org = (await db.execute(select(Organization).where(Organization.id == p.organization_id))).scalar_one()
    return {**orchestrator.AUTOPILOT_DEFAULTS, **(org.autopilot or {})}


@router.put("/settings/autopilot", response_model=AutopilotSettings)
async def set_autopilot(body: AutopilotSettings, p: Principal = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    org = (await db.execute(select(Organization).where(Organization.id == p.organization_id))).scalar_one()
    before = dict(org.autopilot or {})
    org.autopilot = body.model_dump()
    db.add(AuditLog(organization_id=p.organization_id, actor_user_id=p.user_id, action="autopilot.updated",
                    entity_type="organization", entity_id=org.id, before_json=before, after_json=org.autopilot))
    return org.autopilot


@router.post("/companies/{company_id}/portal-link")
async def supplier_link(company_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    """A link to this company's private page. Valid for 60 days; safe to create more than once."""
    company = (
        await db.execute(select(Company).where(Company.id == company_id, Company.organization_id == p.organization_id))
    ).scalar_one_or_none()
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if company.participation_status in ("do_not_contact", "inactive"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"The company is marked {company.participation_status.replace('_', ' ')}")
    db.add(AuditLog(organization_id=p.organization_id, actor_user_id=p.user_id, action="company.portal_link_created",
                    entity_type="company", entity_id=company.id))
    return {"token": portal_service.make_token("supplier", company.id)}


@router.get("/companies/{company_id}/interests")
async def company_interests(company_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[dict]:
    rows = (
        await db.execute(
            select(CompanyInterest, Opportunity.title)
            .join(Opportunity, Opportunity.id == CompanyInterest.opportunity_id)
            .join(Company, Company.id == CompanyInterest.company_id)
            .where(Company.id == company_id, Company.organization_id == p.organization_id)
            .order_by(CompanyInterest.updated_at.desc())
        )
    ).all()
    return [{"opportunity_id": i.opportunity_id, "title": title, "response": i.response, "by": i.responded_by, "at": i.updated_at}
            for i, title in rows]


@router.post("/developments/{dev_id}/buyer-brief")
async def project_brief_link(dev_id: uuid.UUID, body: BriefRequest, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    """Name the developer and get one link covering every package of the project."""
    dev = (
        await db.execute(select(Development).where(Development.id == dev_id, Development.organization_id == p.organization_id).with_for_update())
    ).scalar_one_or_none()
    if dev is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    try:
        return {"token": await portal_service.create_project_brief(db, dev, body.buyer_company_id, p.user_id)}
    except portal_service.PortalError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))


@router.get("/developments/{dev_id}/buyer-brief")
async def project_brief_state(dev_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> dict:
    dev = (
        await db.execute(select(Development).where(Development.id == dev_id, Development.organization_id == p.organization_id))
    ).scalar_one_or_none()
    if dev is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    buyer = (
        (await db.execute(select(Company.legal_name).where(Company.id == dev.buyer_company_id))).scalar_one_or_none()
        if dev.buyer_company_id else None
    )
    view = await portal_service.project_view(db, dev)
    answered = [x for x in view["packages"] if x["your_answer"]]
    return {"buyer": buyer or "", "brief_created_at": dev.buyer_brief_created_at, "packages": len(view["packages"]),
            "answered": len(answered), "authorized": sum(x["your_answer"] == "authorized" for x in answered)}


# ── Public pages: the signed token is the only credential ───────────
@public.get("/company")
@limiter.limit("60/minute")
async def supplier_page(request: Request, token: str = Query(min_length=20, max_length=1000), db: AsyncSession = Depends(get_db)) -> dict:
    try:
        return await portal_service.supplier_view(db, await portal_service.company_for(db, token))
    except ps.Forbidden as exc:
        raise _forbidden(exc)


@public.post("/company")
@limiter.limit("20/minute")
async def supplier_answer(request: Request, body: SupplierAnswer, db: AsyncSession = Depends(get_db)) -> dict:
    try:
        company = await portal_service.company_for(db, body.token)
    except ps.Forbidden as exc:
        raise _forbidden(exc)
    return await portal_service.supplier_respond(
        db, company, name=body.name, interests=body.interests, category_ids=body.category_ids,
        email=body.email or "", may_email=body.may_email,
    )


@public.get("/project")
@limiter.limit("60/minute")
async def project_page(request: Request, token: str = Query(min_length=20, max_length=1000), db: AsyncSession = Depends(get_db)) -> dict:
    try:
        return await portal_service.project_view(db, await portal_service.development_for(db, token))
    except ps.Forbidden as exc:
        raise _forbidden(exc)


@public.post("/project")
@limiter.limit("20/minute")
async def project_answer(request: Request, body: ProjectAnswer, db: AsyncSession = Depends(get_db)) -> dict:
    try:
        dev = await portal_service.development_for(db, body.token)
    except ps.Forbidden as exc:
        raise _forbidden(exc)
    return await portal_service.project_respond(db, dev, name=body.name, answers=body.answers, note=body.note)
