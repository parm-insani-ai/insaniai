"""Contacts, consent, outreach drafts, manual send records, replies, unsubscribe."""

from __future__ import annotations

import html
import uuid

from fastapi import APIRouter, Depends, Form, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core.config import settings
from insani_api.core.db import get_db
from insani_api.core.security import Principal, current_principal, require_admin, require_writer
from insani_api.models import (
    ApprovalRequest,
    AuditLog,
    Communication,
    Company,
    Contact,
    Opportunity,
    Organization,
)
from insani_api.schemas.api import (
    CommunicationEdit,
    CommunicationOut,
    ConsentRecord,
    ContactCreate,
    ContactOut,
    OutreachRequest,
    Page,
    ReplyRecord,
    SenderProfile,
    SenderProfileOut,
    SuppressRequest,
)
from insani_api.services import outreach_service
from insani_api.services.outreach_service import OutreachRefused

router = APIRouter(prefix="/v1", tags=["Outreach"])


async def _company(db: AsyncSession, company_id: uuid.UUID, p: Principal) -> Company:
    company = (
        await db.execute(select(Company).where(Company.id == company_id, Company.organization_id == p.organization_id))
    ).scalar_one_or_none()
    if company is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return company


async def _contact(db: AsyncSession, contact_id: uuid.UUID, p: Principal) -> tuple[Contact, Company]:
    found = (
        await db.execute(
            select(Contact, Company).join(Company, Company.id == Contact.company_id)
            .where(Contact.id == contact_id, Company.organization_id == p.organization_id)
        )
    ).first()
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return found


async def _contact_out(db: AsyncSession, contact: Contact, company: Company) -> ContactOut:
    consent = await outreach_service.consent_for(db, contact.id)
    return ContactOut(
        id=contact.id, company_id=contact.company_id, full_name=contact.full_name, role_title=contact.role_title or "",
        email=contact.email or "", phone=contact.phone or "", source_url=contact.source_url or "",
        consent_status=consent.status if consent else "none", consent_basis=consent.basis if consent else "",
        consent_note=consent.source_note if consent else "", consent_source_url=consent.source_url if consent else "",
        consent_expires_at=consent.expires_at if consent else None,
        blocked_reason=await outreach_service.eligibility(db, contact, company) or "",
    )


# ── Contacts and consent ────────────────────────────────────────────
@router.get("/companies/{company_id}/contacts", response_model=list[ContactOut])
async def list_contacts(
    company_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
):
    company = await _company(db, company_id, p)
    await outreach_service.sync_public_mailbox(db, company)
    contacts = (
        await db.execute(select(Contact).where(Contact.company_id == company.id).order_by(Contact.created_at))
    ).scalars().all()
    return [await _contact_out(db, c, company) for c in contacts]


@router.post("/companies/{company_id}/contacts", response_model=ContactOut, status_code=201)
async def add_contact(
    company_id: uuid.UUID, body: ContactCreate, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
):
    company = await _company(db, company_id, p)
    email = body.email.lower()
    dup = (await db.execute(select(Contact.id).where(Contact.company_id == company.id, Contact.email == email))).first()
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "This company already has a contact with that email")
    contact = Contact(company_id=company.id, full_name=body.full_name, role_title=body.role_title, email=email,
                      phone=body.phone, source_url=body.source_url, verification_status="inferred")
    db.add(contact)
    await db.flush()
    db.add(AuditLog(organization_id=p.organization_id, actor_user_id=p.user_id, action="contact.created",
                    entity_type="contact", entity_id=contact.id, after_json={"company_id": str(company.id)}))
    return await _contact_out(db, contact, company)


@router.post("/contacts/{contact_id}/consent", response_model=ContactOut)
async def record_consent(
    contact_id: uuid.UUID, body: ConsentRecord, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
):
    contact, company = await _contact(db, contact_id, p)
    try:
        await outreach_service.record_consent(
            db, contact, basis=body.basis, source_url=body.source_url, note=body.note,
            user_id=p.user_id, organization_id=p.organization_id,
        )
    except OutreachRefused as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    return await _contact_out(db, contact, company)


@router.post("/contacts/{contact_id}/suppress", response_model=ContactOut)
async def suppress_contact(
    contact_id: uuid.UUID, body: SuppressRequest, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
):
    contact, company = await _contact(db, contact_id, p)
    await outreach_service.suppress(db, contact, note=body.note, organization_id=p.organization_id, user_id=p.user_id)
    return await _contact_out(db, contact, company)


# ── Drafts and their lifecycle ──────────────────────────────────────
async def _out(db: AsyncSession, comm: Communication, note: str = "") -> CommunicationOut:
    org = (await db.execute(select(Organization).where(Organization.id == comm.organization_id))).scalar_one()
    title = (await db.execute(select(Opportunity.title).where(Opportunity.id == comm.opportunity_id))).scalar_one()
    company = (
        (await db.execute(select(Company.legal_name).where(Company.id == comm.company_id))).scalar_one_or_none()
        if comm.company_id else None
    )
    flags = (
        (await db.execute(select(ApprovalRequest.risk_flags_json).where(ApprovalRequest.id == comm.approval_request_id))).scalar_one_or_none()
        if comm.approval_request_id else None
    )
    return CommunicationOut(
        id=comm.id, opportunity_id=comm.opportunity_id, opportunity_title=title, company_id=comm.company_id,
        company_name=company or "", contact_id=comm.contact_id, to_email=comm.to_email, purpose=comm.purpose,
        subject=comm.subject, body=comm.body, full_text=outreach_service.compose(comm, org), status=comm.status,
        drafted_by=comm.drafted_by, sent_method=comm.sent_method, sent_at=comm.sent_at,
        approval_request_id=comm.approval_request_id, risk_flags=[str(f) for f in (flags or [])],
        reply_outcome=comm.reply_outcome, reply_note=comm.reply_note, replied_at=comm.replied_at,
        created_at=comm.created_at, note=note,
    )


async def _comm(db: AsyncSession, comm_id: uuid.UUID, p: Principal) -> Communication:
    comm = (
        await db.execute(
            select(Communication)
            .where(Communication.id == comm_id, Communication.organization_id == p.organization_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if comm is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return comm


@router.post("/opportunities/{opp_id}/outreach", response_model=CommunicationOut, status_code=201)
async def draft_outreach(
    opp_id: uuid.UUID, body: OutreachRequest, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
):
    """Draft one message and put it in Approvals. Refused, with the reason, if consent or sender details are missing."""
    try:
        comm, note = await outreach_service.create_draft(
            db, p.organization_id, opportunity_id=opp_id, contact_id=body.contact_id,
            purpose=body.purpose, user_id=p.user_id,
        )
    except LookupError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    except OutreachRefused as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    return await _out(db, comm, note)


@router.get("/communications", response_model=Page[CommunicationOut])
async def list_communications(
    status_: str | None = Query(None, alias="status", max_length=32),
    opportunity_id: uuid.UUID | None = None,
    company_id: uuid.UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(current_principal),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Communication).where(
        Communication.organization_id == p.organization_id, Communication.direction == "outbound"
    )
    if status_:
        stmt = stmt.where(Communication.status == status_)
    if opportunity_id:
        stmt = stmt.where(Communication.opportunity_id == opportunity_id)
    if company_id:
        stmt = stmt.where(Communication.company_id == company_id)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(Communication.created_at.desc()).limit(limit).offset(offset))).scalars().all()
    return {"items": [await _out(db, c) for c in rows], "total": total}


@router.get("/communications/{comm_id}", response_model=CommunicationOut)
async def get_communication(
    comm_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)
):
    return await _out(db, await _comm(db, comm_id, p))


@router.patch("/communications/{comm_id}", response_model=CommunicationOut)
async def edit_communication(
    comm_id: uuid.UUID, body: CommunicationEdit, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
):
    comm = await _comm(db, comm_id, p)
    try:
        await outreach_service.edit_draft(db, comm, subject=body.subject, body=body.body, user_id=p.user_id)
    except OutreachRefused as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    return await _out(db, comm)


@router.post("/communications/{comm_id}/mark-sent", response_model=CommunicationOut)
async def mark_sent(
    comm_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
):
    """Record that an operator sent an approved message from their own email."""
    comm = await _comm(db, comm_id, p)
    try:
        await outreach_service.mark_sent_manually(db, comm, p.user_id)
    except OutreachRefused as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    return await _out(db, comm)


@router.post("/communications/{comm_id}/reply", response_model=CommunicationOut)
async def record_reply(
    comm_id: uuid.UUID, body: ReplyRecord, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)
):
    comm = await _comm(db, comm_id, p)
    try:
        await outreach_service.record_reply(db, comm, outcome=body.outcome, note=body.note, user_id=p.user_id)
    except OutreachRefused as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    return await _out(db, comm)


# ── Sender profile ──────────────────────────────────────────────────
def _profile(org: Organization) -> SenderProfileOut:
    return SenderProfileOut(
        **{k: str((org.sender_profile or {}).get(k) or "") for k in SenderProfile.model_fields},
        complete=outreach_service.sender_problem(org) is None,
        email_provider=settings.email_provider,
        external_actions_enabled=settings.external_actions_enabled,
        unsubscribe_link_public=outreach_service.unsubscribe_link_is_public(),
        consent_bases=outreach_service.CONSENT_BASES,
    )


@router.get("/settings/sender-profile", response_model=SenderProfileOut)
async def get_sender_profile(p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)):
    return _profile((await db.execute(select(Organization).where(Organization.id == p.organization_id))).scalar_one())


@router.put("/settings/sender-profile", response_model=SenderProfileOut)
async def set_sender_profile(
    body: SenderProfile, p: Principal = Depends(require_admin), db: AsyncSession = Depends(get_db)
):
    org = (await db.execute(select(Organization).where(Organization.id == p.organization_id))).scalar_one()
    before = dict(org.sender_profile or {})
    org.sender_profile = {k: v.strip() for k, v in body.model_dump().items()}
    db.add(AuditLog(organization_id=p.organization_id, actor_user_id=p.user_id, action="sender_profile.updated",
                    entity_type="organization", entity_id=org.id, before_json=before, after_json=org.sender_profile))
    await db.flush()
    return _profile(org)


# ── Public unsubscribe (no account; the signed token is the credential) ──
_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Unsubscribe</title><body style="font-family:system-ui,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1rem;color:#14181f">
<h1 style="font-size:1.25rem">{title}</h1><p>{text}</p>{form}</body></html>"""


def _page(title: str, text: str, form: str = "") -> HTMLResponse:
    return HTMLResponse(_PAGE.format(title=html.escape(title), text=html.escape(text), form=form))


@router.get("/public/unsubscribe", response_class=HTMLResponse, include_in_schema=False)
async def unsubscribe_page(token: str = Query(max_length=600)):
    if outreach_service.read_unsubscribe_token(token) is None:
        return _page("This link is not valid", "Reply to the email you received and ask to be removed.")
    form = (
        '<form method="post"><input type="hidden" name="token" value="' + html.escape(token, quote=True) + '">'
        '<button style="padding:.5rem 1rem;font-size:1rem">Stop these emails</button></form>'
    )
    return _page("Stop receiving emails from us?", "You will not be contacted at this address again.", form)


@router.post("/public/unsubscribe", response_class=HTMLResponse, include_in_schema=False)
async def unsubscribe(token: str = Form(max_length=600), db: AsyncSession = Depends(get_db)):
    contact_id = outreach_service.read_unsubscribe_token(token)
    contact = (
        (await db.execute(select(Contact).where(Contact.id == contact_id))).scalar_one_or_none() if contact_id else None
    )
    if contact is not None:
        org_id = (
            await db.execute(select(Company.organization_id).where(Company.id == contact.company_id))
        ).scalar_one_or_none()
        await outreach_service.suppress(db, contact, note="Unsubscribed using the link in an email", organization_id=org_id)
    # Same answer whether or not the token matched, so the page reveals nothing.
    return _page("You are unsubscribed", "You will not be contacted at this address again.")
