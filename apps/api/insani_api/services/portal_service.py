"""Private pages that do the work for the other side of the marketplace.

Supplier page: a company sees the real projects that fit what it does and
answers with one click. It can correct its trades and agree to be emailed.
What the company says about itself is the best evidence we can hold, so it
is stored at the `confirmed` tier.

Project brief: a developer sees every package we think their project needs,
with how many firms we could bring, and ticks the ones they want quotes on.
Each tick is the buyer's own confirmation; the request for quotes is then
drafted for the operator automatically.

Both pages are opened with a signed, expiring token and need no account.
Neither shows dollar estimates, and neither names other companies.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import jwt
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core.config import settings
from insani_api.models import (
    AuditLog,
    Company,
    CompanyCapability,
    CompanyInterest,
    Consent,
    Contact,
    Development,
    MarketplaceCategory,
    Opportunity,
    OpportunityMatch,
    ProcurementEvent,
    ProcurementRequirement,
)
from insani_api.schemas.agent_io import SourceRef
from insani_api.services import opportunity_state
from insani_api.services import procurement_service as ps
from insani_api.services.ingest_service import _record_evidence

LINK_DAYS = 60
OPEN_STAGES = ("discovered", "researched", "matched", "pending_verification", "buyer_contacted",
               "supplier_interest_confirmed", "demand_verified", "buyer_authorization_obtained")
MAX_PROJECTS_SHOWN = 25
_PATH = ["discovered", "researched", "matched", "pending_verification", "buyer_contacted", "demand_verified",
         "buyer_authorization_obtained"]


class PortalError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def make_token(kind: str, subject: uuid.UUID, **extra: str) -> str:
    payload = {"type": kind, "sub": str(subject), "exp": _now() + timedelta(days=LINK_DAYS), **extra}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def read_token(kind: str, token: str) -> dict:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise ps.Forbidden("This link is not valid or has expired") from exc
    if payload.get("type") != kind:
        raise ps.Forbidden("This link is not valid or has expired")
    return payload


def web_is_public() -> bool:
    host = urlsplit(settings.web_public_url).hostname or ""
    return bool(host) and host not in ("localhost", "127.0.0.1", "0.0.0.0", "::1") and not host.endswith(".local")


def supplier_url(company_id: uuid.UUID) -> str:
    return f"{settings.web_public_url}/p/company/{make_token('supplier', company_id)}"


def project_facts(dev: Development) -> dict:
    """Public-record facts about a project. Never a dollar figure."""
    return {"name": dev.name, "address": dev.address or "", "type": (dev.development_type or "").replace("_", " "),
            "storeys": dev.floors, "units": dev.residential_units, "stage": dev.status.replace("_", " ")}


# ── Supplier page ───────────────────────────────────────────────────
async def company_for(db: AsyncSession, token: str) -> Company:
    payload = read_token("supplier", token)
    company = (await db.execute(select(Company).where(Company.id == uuid.UUID(payload["sub"])))).scalar_one_or_none()
    if company is None or company.participation_status in ("do_not_contact", "inactive"):
        raise ps.Forbidden("This link is not valid or has expired")
    return company


async def supplier_view(db: AsyncSession, company: Company) -> dict:
    categories = (await db.execute(select(MarketplaceCategory).order_by(MarketplaceCategory.category_type.desc(), MarketplaceCategory.name))).scalars().all()
    mine = set(
        (await db.execute(select(CompanyCapability.category_id).where(CompanyCapability.company_id == company.id))).scalars()
    )
    answers = dict(
        (await db.execute(
            select(CompanyInterest.opportunity_id, CompanyInterest.response).where(CompanyInterest.company_id == company.id)
        )).all()
    )
    rows = (
        await db.execute(
            select(Opportunity, Development, MarketplaceCategory)
            .join(ProcurementRequirement, ProcurementRequirement.id == Opportunity.requirement_id)
            .join(Development, Development.id == ProcurementRequirement.development_id)
            .join(MarketplaceCategory, MarketplaceCategory.id == ProcurementRequirement.marketplace_category_id)
            .where(
                Opportunity.organization_id == company.organization_id,
                Opportunity.stage.in_(OPEN_STAGES),
                MarketplaceCategory.id.in_(mine) if mine else MarketplaceCategory.id.is_(None),
            )
            # Largest projects first; the size itself is not shown.
            .order_by(ProcurementRequirement.estimated_value_high.desc().nulls_last(), Opportunity.id)
            .limit(MAX_PROJECTS_SHOWN)
        )
    ).all()
    return {
        "company": company.legal_name,
        "profile_confirmed": company.profile_confirmed_at is not None,
        "categories": [{"id": c.id, "name": c.name, "kind": c.category_type, "yours": c.id in mine} for c in categories],
        "projects": [
            {"opportunity_id": opp.id, "need": cat.name, "kind": cat.category_type, "confirmed_by_owner": opp.confidence == "confirmed",
             **project_facts(dev), "your_answer": answers.get(opp.id, "")}
            for opp, dev, cat in rows
        ],
    }


async def supplier_respond(
    db: AsyncSession, company: Company, *, name: str, interests: dict[uuid.UUID, str],
    category_ids: list[uuid.UUID] | None, email: str, may_email: bool,
) -> dict:
    name = name.strip()[:255]
    # Only opportunities this organization holds; anything else in the payload is ignored.
    valid = set(
        (await db.execute(
            select(Opportunity.id).where(Opportunity.organization_id == company.organization_id, Opportunity.id.in_(interests))
        )).scalars()
    ) if interests else set()
    existing = {
        i.opportunity_id: i for i in (
            await db.execute(select(CompanyInterest).where(CompanyInterest.company_id == company.id))
        ).scalars()
    }
    for opp_id, answer in interests.items():
        if opp_id not in valid or answer not in ("interested", "not_interested"):
            continue
        row = existing.get(opp_id)
        if row is None:
            db.add(CompanyInterest(company_id=company.id, opportunity_id=opp_id, response=answer, responded_by=name))
        else:
            row.response, row.responded_by = answer, name
    said_yes = any(a == "interested" and o in valid for o, a in interests.items())
    if said_yes and company.participation_status in ("discovered", "researched", "contacted"):
        company.participation_status = "interested"

    if category_ids is not None:
        # The company's own statement of what it does replaces our guesses.
        known = {
            c.id: c for c in (await db.execute(select(MarketplaceCategory).where(MarketplaceCategory.id.in_(category_ids)))).scalars()
        } if category_ids else {}
        await db.execute(delete(CompanyCapability).where(CompanyCapability.company_id == company.id))
        for cat in known.values():
            db.add(CompanyCapability(company_id=company.id, category_id=cat.id, verified=True))
        company.profile_confirmed_at, company.profile_confirmed_by = _now(), name
        by_kind: dict[str, list[str]] = {}
        for cat in known.values():
            by_kind.setdefault({"trade": "trades", "material": "materials", "equipment": "equipment"}[cat.category_type], []).append(cat.slug)
        await _record_evidence(
            db, entity_type="company", entity_id=company.id,
            fields={k: ", ".join(sorted(v)) for k, v in by_kind.items()}, confidence="confirmed",
            sources=[SourceRef(url=f"{settings.web_public_url}/p/company", publisher=f"Stated by the company ({name})")],
            agent_run_id=None,
        )

    consented = False
    email = email.strip().lower()
    if may_email and email:
        contact = (
            await db.execute(select(Contact).where(Contact.company_id == company.id, Contact.email == email))
        ).scalars().first()
        if contact is None:
            contact = Contact(company_id=company.id, full_name=name, email=email, verification_status="confirmed",
                              source_url=f"{settings.web_public_url}/p/company")
            db.add(contact)
            await db.flush()
        consent = (await db.execute(select(Consent).where(Consent.contact_id == contact.id, Consent.channel == "email"))).scalar_one_or_none()
        if consent is None or consent.status != "suppressed":  # an earlier "stop" is never undone by a tick box
            if consent is None:
                consent = Consent(contact_id=contact.id, channel="email", status="granted")
                db.add(consent)
            consent.status, consent.basis, consent.expires_at = "granted", "express", None
            consent.source_note = f"{name} ticked “you may email me about these projects” on the company's Mardana page"
            consent.recorded_at = _now()
            contact.outreach_eligible = True
            consented = True
    db.add(AuditLog(organization_id=company.organization_id, action="company.portal_response", entity_type="company",
                    entity_id=company.id, after_json={"by": name, "answers": len(valid), "profile": category_ids is not None,
                                                      "consented": consented}))
    await db.flush()
    return {"recorded": True, "answers": len(valid), "may_email": consented}


# ── Project brief for the developer ─────────────────────────────────
async def create_project_brief(db: AsyncSession, dev: Development, buyer_company_id: uuid.UUID, user_id) -> str:
    buyer = (
        await db.execute(select(Company).where(Company.id == buyer_company_id, Company.organization_id == dev.organization_id))
    ).scalar_one_or_none()
    if buyer is None:
        raise PortalError("Buyer company not found")
    open_reqs = (
        await db.execute(
            select(ProcurementRequirement)
            .join(Opportunity, Opportunity.requirement_id == ProcurementRequirement.id)
            .where(ProcurementRequirement.development_id == dev.id, Opportunity.stage.in_(OPEN_STAGES))
        )
    ).scalars().all()
    if not open_reqs:
        raise PortalError("This project has no open opportunities yet. Use “Work out trade opportunities” first.")
    dev.buyer_company_id, dev.buyer_brief_created_at = buyer.id, _now()
    for req in open_reqs:
        if not req.buyer_response:
            req.buyer_company_id = buyer.id
    db.add(AuditLog(organization_id=dev.organization_id, actor_user_id=user_id, action="development.buyer_brief_created",
                    entity_type="development", entity_id=dev.id, after_json={"buyer": buyer.legal_name}))
    await db.flush()
    return make_token("project", dev.id, buyer=str(buyer.id))


async def _brief_rows(db: AsyncSession, dev: Development):
    return (
        await db.execute(
            select(Opportunity, ProcurementRequirement, MarketplaceCategory)
            .join(ProcurementRequirement, ProcurementRequirement.id == Opportunity.requirement_id)
            .join(MarketplaceCategory, MarketplaceCategory.id == ProcurementRequirement.marketplace_category_id)
            .where(ProcurementRequirement.development_id == dev.id, Opportunity.stage.not_in(("cancelled", "expired", "lost", "on_hold")))
            .order_by(MarketplaceCategory.category_type.desc(), MarketplaceCategory.name)
        )
    ).all()


async def development_for(db: AsyncSession, token: str) -> Development:
    payload = read_token("project", token)
    dev = (await db.execute(select(Development).where(Development.id == uuid.UUID(payload["sub"])))).scalar_one_or_none()
    # A link issued for a different buyer stops working if the operator changes who the buyer is.
    if dev is None or str(dev.buyer_company_id) != payload.get("buyer"):
        raise ps.Forbidden("This link is not valid or has expired")
    return dev


async def project_view(db: AsyncSession, dev: Development) -> dict:
    rows = await _brief_rows(db, dev)
    ids = [opp.id for opp, _, _ in rows]
    firms = dict(
        (await db.execute(
            select(OpportunityMatch.opportunity_id, func.count()).where(OpportunityMatch.opportunity_id.in_(ids))
            .group_by(OpportunityMatch.opportunity_id)
        )).all()
    ) if ids else {}
    keen = dict(
        (await db.execute(
            select(CompanyInterest.opportunity_id, func.count())
            .where(CompanyInterest.opportunity_id.in_(ids), CompanyInterest.response == "interested")
            .group_by(CompanyInterest.opportunity_id)
        )).all()
    ) if ids else {}
    return {
        "project": project_facts(dev),
        "choices": ps.BUYER_RESPONSES,
        "packages": [
            {"opportunity_id": opp.id, "need": cat.name, "kind": cat.category_type,
             # How many firms we could approach, and how many have already said they want the work. No names.
             "firms_available": firms.get(opp.id, 0), "firms_interested": keen.get(opp.id, 0),
             "your_answer": req.buyer_response, "answered_by": req.buyer_responder_name}
            for opp, req, cat in rows
        ],
    }


async def _advance(db: AsyncSession, opp: Opportunity, target: str, note: str) -> None:
    """Walk an opportunity forward along the normal path, one allowed step at a time."""
    if opp.stage == "supplier_interest_confirmed":
        await opportunity_state.transition(db, opp, "demand_verified", note=note)
    while opp.stage in _PATH and _PATH.index(opp.stage) < _PATH.index(target):
        await opportunity_state.transition(db, opp, _PATH[_PATH.index(opp.stage) + 1], note=note)


def draft_scope(dev: Development, cat: MarketplaceCategory) -> str:
    facts = project_facts(dev)
    shape = ", ".join(x for x in (
        facts["type"] and f"{facts['type']} project", facts["storeys"] and f"{facts['storeys']} storeys",
        facts["units"] and f"{facts['units']} units") if x)
    verb = {"trade": "Carry out all", "material": "Supply", "equipment": "Provide on hire"}[cat.category_type]
    return (
        f"{verb} {cat.name.lower()} for {dev.name}{f' at {dev.address}' if dev.address else ''}"
        f"{f' ({shape})' if shape else ''}.\n\n"
        "DRAFT PREPARED AUTOMATICALLY FROM PUBLIC RECORDS. Before sending to the buyer, replace this paragraph with "
        "the real scope: quantities, drawings and specification references, site conditions, schedule, and anything excluded."
    )


async def project_respond(db: AsyncSession, dev: Development, *, name: str, answers: dict[uuid.UUID, str], note: str) -> dict:
    name = name.strip()[:255]
    rows = {opp.id: (opp, req, cat) for opp, req, cat in await _brief_rows(db, dev)}
    recorded = drafted = 0
    for opp_id, answer in answers.items():
        if opp_id not in rows or answer not in ps.BUYER_RESPONSES:
            continue
        opp, req, cat = rows[opp_id]
        if req.buyer_response:
            continue  # the first answer stands
        said = f"{name} answered on the project brief: {ps.BUYER_RESPONSES[answer]}"
        req.buyer_response, req.buyer_responder_name = answer, name
        req.buyer_response_note, req.buyer_responded_at = note.strip()[:4000], _now()
        req.buyer_company_id = req.buyer_company_id or dev.buyer_company_id
        if answer == "not_needed":
            await opportunity_state.transition(db, opp, "disqualified", note=said)
        else:
            req.requirement_tier = opp.confidence = "confirmed"
            await _advance(db, opp, "buyer_authorization_obtained" if answer == "authorized" else "demand_verified", said)
        recorded += 1
        db.add(AuditLog(organization_id=dev.organization_id, action="opportunity.buyer_responded", entity_type="opportunity",
                        entity_id=opp.id, after_json={"response": answer, "by": name, "via": "project brief"}, note=said[:500]))
        if answer == "authorized" and opp.stage == "buyer_authorization_obtained":
            # Do the next piece of work for the operator: a request for quotes, ready to edit.
            has_event = (await db.execute(select(ProcurementEvent.id).where(ProcurementEvent.opportunity_id == opp.id))).first()
            if not has_event:
                event = await ps.create_event(db, opp, None)
                event.scope_summary = draft_scope(dev, cat)
                drafted += 1
    await db.flush()
    return {"recorded": recorded, "requests_drafted": drafted}
