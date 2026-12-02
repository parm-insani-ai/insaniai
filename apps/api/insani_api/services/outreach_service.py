"""Outreach: who may be contacted, what a message must contain, and its lifecycle.

Two gates, both enforced here in code (working rules 2 and 5):

1. Consent. A draft is refused unless the contact has a recorded, unexpired
   lawful basis for email and nobody has suppressed it. Checked again at
   approval and again when a message is marked sent.
2. Approval. A draft exists only together with a pending approval request.

Every message is composed as: the editable text, then a fixed statement of
what the message is and is not, then the sender's identity, mailing address
and an unsubscribe link. The last three parts cannot be edited away.

This module records the basis an operator asserts. It does not decide whether
that basis is legally sufficient under CASL; that judgement is the operator's.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.adapters.llm import outreach_draft
from insani_api.adapters.llm.company_research import LLMNotConfigured
from insani_api.core.config import settings
from insani_api.models import (
    ApprovalRequest,
    AuditLog,
    Communication,
    Company,
    Consent,
    Contact,
    Development,
    MarketplaceCategory,
    Opportunity,
    Organization,
    ProcurementRequirement,
)
from insani_api.services import approval_service

CATEGORY = "communication.email.send"
CONSENT_BASES = {
    "express": "The recipient agreed to receive messages from us",
    "existing_business_relationship": "We have done business with them in the last two years",
    "conspicuous_publication": "They publish this business address without a no-solicitation notice, "
                               "and the message relates to their business role",
}
SENDER_FIELDS = ("legal_name", "mailing_address", "reply_email")
OPEN_STATUSES = ("pending_approval", "approved")
BLOCKED_COMPANY_STATUSES = ("do_not_contact", "inactive")
REPLY_OUTCOMES = ("interested", "not_interested", "unsubscribe", "other")

DISCLOSURE = {
    "supplier_interest": (
        "To be clear: this is an early enquiry, not a tender or a request for quotation. We inferred from "
        "public municipal records that this project may need this work. The project's owner has not "
        "confirmed that, and has not asked us to contact you."
    ),
    "buyer_verification": (
        "To be clear: we found this project in public municipal records. We are not acting for any "
        "contractor, and nothing in this message is an offer or a quotation."
    ),
}
# Wording that would misrepresent an inferred need. Flagged for the approver.
_RISKY = [
    (re.compile(r"\b(invitation to (tender|bid)|request for (proposal|quotation|quote)s?|rfp|rfq)\b", re.I),
     "Reads like a formal procurement document"),
    (re.compile(r"\b(has been|was|were|been) awarded\b|\bcontract award\b", re.I), "Mentions an award"),
    (re.compile(r"\bon behalf of (the )?(owner|developer|client)\b", re.I), "Claims to act for the project owner"),
    (re.compile(r"\$\s?\d"), "Contains a dollar figure; package estimates must not be used externally"),
    (re.compile(r"\b(guarantee|guaranteed|urgent|act now|limited time)\b", re.I), "Pressure or guarantee wording"),
]


class OutreachRefused(Exception):
    """A deterministic refusal with a reason an operator can act on."""


def lint(subject: str, body: str) -> list[str]:
    text = f"{subject}\n{body}"
    return [reason for pattern, reason in _RISKY if pattern.search(text)]


def unsubscribe_token(contact_id: uuid.UUID) -> str:
    return jwt.encode({"type": "unsub", "sub": str(contact_id)}, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def read_unsubscribe_token(token: str) -> uuid.UUID | None:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        return uuid.UUID(payload["sub"]) if payload.get("type") == "unsub" else None
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def unsubscribe_link_is_public() -> bool:
    host = urlsplit(settings.api_public_url).hostname or ""
    return bool(host) and host not in ("localhost", "127.0.0.1", "0.0.0.0", "::1") and not host.endswith(".local")


def supplier_page_is_public() -> bool:
    from insani_api.services import portal_service

    return portal_service.web_is_public()


def supplier_url(company_id: uuid.UUID) -> str:
    from insani_api.services import portal_service

    return portal_service.supplier_url(company_id)


def sender_problem(org: Organization) -> str | None:
    missing = [f for f in SENDER_FIELDS if not str((org.sender_profile or {}).get(f) or "").strip()]
    return f"Sender details are incomplete in Settings (missing: {', '.join(missing)})" if missing else None


def compose(comm: Communication, org: Organization) -> str:
    """The full text a recipient would receive."""
    s = org.sender_profile or {}
    lines = [comm.body.strip()]
    if comm.purpose == "supplier_interest" and comm.company_id and supplier_page_is_public():
        # Give them something useful and a one-click way to answer, instead of asking for a reply.
        lines += ["", "You can see this and the other Halifax projects that fit your work, and tell us in one click "
                      f"which ones interest you (no account needed): {supplier_url(comm.company_id)}"]
    lines += ["", DISCLOSURE[comm.purpose], "", "--", s.get("legal_name", ""), s.get("mailing_address", "")]
    lines.append(" · ".join(x for x in (s.get("reply_email", ""), s.get("phone", "")) if x))
    # Replying always works. The one-click link is added only when this server is
    # reachable from the internet; a link to localhost would be a dead unsubscribe.
    stop = 'To stop receiving messages from us, reply with the word "unsubscribe"'
    if comm.contact_id and unsubscribe_link_is_public():
        stop += f", or use this link: {settings.api_public_url}/v1/public/unsubscribe?token={unsubscribe_token(comm.contact_id)}"
    return "\n".join([*lines, "", stop + ("" if stop.endswith(")") or "http" in stop else ".")])


async def consent_for(db: AsyncSession, contact_id: uuid.UUID) -> Consent | None:
    return (
        await db.execute(select(Consent).where(Consent.contact_id == contact_id, Consent.channel == "email"))
    ).scalar_one_or_none()


async def eligibility(db: AsyncSession, contact: Contact, company: Company) -> str | None:
    """None if this contact may be emailed now, otherwise the reason not."""
    if company.participation_status in BLOCKED_COMPANY_STATUSES:
        return f"The company is marked {company.participation_status.replace('_', ' ')}"
    if not contact.email:
        return "The contact has no email address"
    consent = await consent_for(db, contact.id)
    if consent is None:
        return "No lawful basis for contact is recorded for this address"
    if consent.status == "suppressed":
        return "This address has asked not to be contacted"
    if consent.status != "granted":
        return f"Consent is {consent.status}"
    if consent.expires_at and consent.expires_at < datetime.now(timezone.utc):
        return "The recorded basis for contact has expired"
    return None


async def sync_public_mailbox(db: AsyncSession, company: Company) -> None:
    """A researched general mailbox becomes a contact. It gets no consent automatically."""
    if not company.public_email:
        return
    exists = (
        await db.execute(
            select(Contact.id).where(Contact.company_id == company.id, Contact.email == company.public_email)
        )
    ).first()
    if exists is None:
        db.add(Contact(company_id=company.id, full_name="General office", role_title="Shared mailbox",
                       email=company.public_email, phone=company.public_phone or "",
                       source_url=company.website or "", verification_status="reported"))
        await db.flush()


async def record_consent(
    db: AsyncSession, contact: Contact, *, basis: str, source_url: str, note: str, user_id: uuid.UUID,
    organization_id: uuid.UUID,
) -> Consent:
    if basis not in CONSENT_BASES:
        raise OutreachRefused("Unknown basis")
    if basis == "conspicuous_publication" and not source_url:
        raise OutreachRefused("Give the web address where this email address is published")
    if basis in ("express", "existing_business_relationship") and not note.strip():
        raise OutreachRefused("Describe how and when (for example: 'agreed by phone, 12 Nov 2026')")
    consent = await consent_for(db, contact.id)
    if consent and consent.status == "suppressed":
        raise OutreachRefused("This address has asked not to be contacted; that cannot be overridden here")
    if consent is None:
        consent = Consent(contact_id=contact.id, channel="email", status="granted")
        db.add(consent)
    consent.status, consent.basis, consent.source_url, consent.source_note = "granted", basis, source_url, note.strip()
    consent.recorded_by_user_id = user_id
    consent.recorded_at = datetime.now(timezone.utc)
    # Implied consent from an existing business relationship lasts two years under CASL.
    consent.expires_at = (
        datetime.now(timezone.utc) + timedelta(days=730) if basis == "existing_business_relationship" else None
    )
    contact.outreach_eligible = True
    db.add(AuditLog(organization_id=organization_id, actor_user_id=user_id, action="consent.recorded",
                    entity_type="contact", entity_id=contact.id, after_json={"basis": basis, "source_url": source_url}))
    await db.flush()
    return consent


async def suppress(
    db: AsyncSession, contact: Contact, *, note: str, organization_id: uuid.UUID | None,
    user_id: uuid.UUID | None = None,
) -> None:
    """Stop all email to this contact, now. Used by operators and by the unsubscribe link."""
    consent = await consent_for(db, contact.id)
    if consent is None:
        consent = Consent(contact_id=contact.id, channel="email", status="suppressed")
        db.add(consent)
    consent.status, consent.source_note, consent.expires_at = "suppressed", note[:2000], None
    consent.recorded_at = datetime.now(timezone.utc)
    contact.outreach_eligible = False
    # Anything not yet sent to this address is withdrawn.
    for comm in (
        await db.execute(
            select(Communication).where(Communication.contact_id == contact.id, Communication.status.in_(OPEN_STATUSES))
        )
    ).scalars():
        comm.status = "withdrawn"
        if comm.approval_request_id:
            req = (await db.execute(select(ApprovalRequest).where(ApprovalRequest.id == comm.approval_request_id))).scalar_one()
            if req.status == "pending":
                req.status, req.operator_note = "rejected", "Withdrawn: recipient unsubscribed"
    db.add(AuditLog(organization_id=organization_id, actor_user_id=user_id, action="consent.suppressed",
                    entity_type="contact", entity_id=contact.id, note=note[:500]))
    await db.flush()


def template(facts: dict[str, Any]) -> tuple[str, str]:
    where = facts["project_address"] or facts["project_name"]
    if facts["purpose"] == "buyer_verification":
        return (
            f"Question about your project at {where}",
            f"Hello,\n\nWe are {facts['sender']}, a Halifax construction marketplace. Public municipal records show "
            f"a {facts['project_type']} project at {where}.\n\nAre you still looking for a "
            f"{facts['trade'].lower()} contractor for it? If so we can introduce qualified local firms. "
            "A one-line reply is enough.",
        )
    return (
        f"Possible {facts['trade'].lower()} work: {where}",
        f"Hello,\n\nWe are {facts['sender']}, a Halifax construction marketplace. Public municipal records show "
        f"a {facts['project_type']} project at {where}. Projects like it normally need {facts['trade'].lower()} "
        f"work, and public records suggest {facts['company']} does that kind of work.\n\nWould you want to hear "
        "about it if the need is confirmed? A one-line reply is enough.",
    )


async def create_draft(
    db: AsyncSession,
    organization_id: uuid.UUID,
    *,
    opportunity_id: uuid.UUID,
    contact_id: uuid.UUID,
    purpose: str = "supplier_interest",
    user_id: uuid.UUID | None = None,
    llm_client: Any | None = None,
) -> tuple[Communication, str]:
    """Create a draft and its approval request, or raise OutreachRefused. Returns (draft, note)."""
    if purpose not in DISCLOSURE:
        raise OutreachRefused("Unknown purpose")
    org = (await db.execute(select(Organization).where(Organization.id == organization_id))).scalar_one()
    if problem := sender_problem(org):
        raise OutreachRefused(problem)
    row = (
        await db.execute(
            select(Opportunity, ProcurementRequirement, Development, MarketplaceCategory)
            .join(ProcurementRequirement, ProcurementRequirement.id == Opportunity.requirement_id)
            .join(Development, Development.id == ProcurementRequirement.development_id)
            .join(MarketplaceCategory, MarketplaceCategory.id == ProcurementRequirement.marketplace_category_id)
            .where(Opportunity.id == opportunity_id, Opportunity.organization_id == organization_id)
        )
    ).first()
    found = (
        await db.execute(
            select(Contact, Company)
            .join(Company, Company.id == Contact.company_id)
            .where(Contact.id == contact_id, Company.organization_id == organization_id)
        )
    ).first()
    if row is None or found is None:
        raise LookupError("Opportunity or contact not found")
    opp, _, dev, category = row
    contact, company = found
    if reason := await eligibility(db, contact, company):
        raise OutreachRefused(reason)
    already = (
        await db.execute(
            select(Communication.id).where(
                Communication.opportunity_id == opp.id, Communication.contact_id == contact.id,
                Communication.status.in_((*OPEN_STATUSES, "sent")),
            )
        )
    ).first()
    if already:
        raise OutreachRefused("This contact already has a message about this opportunity")

    facts = {
        "purpose": purpose, "sender": org.sender_profile["legal_name"], "company": company.legal_name,
        "trade": category.name, "project_name": dev.name, "project_address": dev.address or "",
        "project_type": (dev.development_type or "construction").replace("_", " "),
        "project_stage": dev.status.replace("_", " "),
    }
    subject, body = template(facts)
    drafted_by, note = "template", ""
    if settings.outreach_draft_with_model and (llm_client is not None or settings.anthropic_api_key):
        try:
            subject, body, _ = await outreach_draft.draft(facts, client=llm_client)
            drafted_by = "model"
        except (outreach_draft.DraftFailed, LLMNotConfigured) as exc:
            note = f"AI drafting failed ({exc}); the standard template was used instead."

    comm = Communication(
        organization_id=organization_id, opportunity_id=opp.id, company_id=company.id, contact_id=contact.id,
        direction="outbound", channel="email", purpose=purpose, to_email=contact.email, subject=subject[:500],
        body=body, status="pending_approval", drafted_by=drafted_by, created_by_user_id=user_id,
    )
    db.add(comm)
    await db.flush()
    consent = await consent_for(db, contact.id)
    req = await approval_service.propose(
        db,
        approval_service.ProposeArgs(
            organization_id=organization_id, category=CATEGORY,
            proposed_action=_proposed(comm, org),
            supporting_evidence={
                "opportunity": opp.title, "requirement_basis": "inferred from public municipal records",
                "consent_basis": consent.basis, "consent_source_url": consent.source_url,
                "consent_note": consent.source_note, "drafted_by": drafted_by,
            },
            affected_parties=[company.legal_name],
            risk_flags=lint(subject, body),
            target_type="communication", target_id=comm.id,
        ),
    )
    comm.approval_request_id = req.id
    await db.flush()
    return comm, note


def _proposed(comm: Communication, org: Organization) -> dict:
    return {"to": comm.to_email, "subject": comm.subject, "body": compose(comm, org)}


async def edit_draft(
    db: AsyncSession, comm: Communication, *, subject: str, body: str, user_id: uuid.UUID
) -> Communication:
    if comm.status != "pending_approval":
        raise OutreachRefused("Only a message awaiting approval can be edited")
    org = (await db.execute(select(Organization).where(Organization.id == comm.organization_id))).scalar_one()
    before = {"subject": comm.subject, "body": comm.body}
    comm.subject, comm.body = subject.strip()[:500], body.strip()
    req = (await db.execute(select(ApprovalRequest).where(ApprovalRequest.id == comm.approval_request_id))).scalar_one()
    req.proposed_action_json = _proposed(comm, org)
    req.risk_flags_json = lint(comm.subject, comm.body)
    db.add(AuditLog(organization_id=comm.organization_id, actor_user_id=user_id, action="communication.edited",
                    entity_type="communication", entity_id=comm.id, before_json=before,
                    after_json={"subject": comm.subject, "body": comm.body}))
    await db.flush()
    return comm


async def _recheck(db: AsyncSession, comm: Communication) -> tuple[Contact, Company]:
    found = (
        await db.execute(
            select(Contact, Company).join(Company, Company.id == Contact.company_id).where(Contact.id == comm.contact_id)
        )
    ).first()
    if found is None:
        raise OutreachRefused("The contact no longer exists")
    if reason := await eligibility(db, *found):
        raise OutreachRefused(reason)
    return found


async def on_approved(db: AsyncSession, comm: Communication, providers: dict) -> dict:
    """Called by the action executor once an operator approves the message."""
    contact, _ = await _recheck(db, comm)  # consent may have changed since the draft
    org = (await db.execute(select(Organization).where(Organization.id == comm.organization_id))).scalar_one()
    provider = providers.get(settings.email_provider)
    if provider is None or not settings.external_actions_enabled:
        comm.status = "approved"  # nothing is sent by the system; an operator sends it and records that
        return {"sent": False, "reason": "No email provider is enabled; send manually and mark it sent"}
    try:
        result = await provider(
            {"to": contact.email, "from": org.sender_profile.get("reply_email"), "subject": comm.subject,
             "body": compose(comm, org), "correlation_id": str(comm.id)}
        )
    except Exception as exc:  # the mail server said no: nothing was sent, so nothing is recorded as sent
        raise OutreachRefused(f"The email could not be sent ({type(exc).__name__}: {exc}). It is still awaiting approval.") from exc
    await _mark_sent(db, comm, "provider", None)
    comm.external_message_id = str(result.get("external_message_id", ""))[:255]
    return {"sent": True, "external_message_id": comm.external_message_id, "correlation_id": str(comm.id)}


async def _mark_sent(db: AsyncSession, comm: Communication, method: str, user_id: uuid.UUID | None) -> None:
    comm.status, comm.sent_method, comm.sent_at = "sent", method, datetime.now(timezone.utc)
    company = (await db.execute(select(Company).where(Company.id == comm.company_id))).scalar_one_or_none()
    if company and company.participation_status in ("discovered", "researched"):
        company.participation_status = "contacted"
    db.add(AuditLog(organization_id=comm.organization_id, actor_user_id=user_id, action=f"communication.sent.{method}",
                    entity_type="communication", entity_id=comm.id, after_json={"to": comm.to_email}))
    await db.flush()


async def mark_sent_manually(db: AsyncSession, comm: Communication, user_id: uuid.UUID) -> None:
    if comm.status != "approved":
        raise OutreachRefused("Only an approved message can be marked as sent")
    await _recheck(db, comm)
    await _mark_sent(db, comm, "manual", user_id)


async def record_reply(db: AsyncSession, comm: Communication, *, outcome: str, note: str, user_id: uuid.UUID) -> None:
    if comm.status != "sent":
        raise OutreachRefused("A reply can only be recorded for a message that was sent")
    if outcome not in REPLY_OUTCOMES:
        raise OutreachRefused("Unknown outcome")
    comm.reply_outcome, comm.reply_note, comm.replied_at = outcome, note.strip()[:5000], datetime.now(timezone.utc)
    company = (await db.execute(select(Company).where(Company.id == comm.company_id))).scalar_one_or_none()
    if outcome == "interested" and company and company.participation_status in ("discovered", "researched", "contacted"):
        company.participation_status = "interested"
    if outcome == "unsubscribe" and comm.contact_id:
        contact = (await db.execute(select(Contact).where(Contact.id == comm.contact_id))).scalar_one()
        await suppress(db, contact, note="Asked to unsubscribe in a reply", organization_id=comm.organization_id, user_id=user_id)
    db.add(AuditLog(organization_id=comm.organization_id, actor_user_id=user_id, action="communication.reply_recorded",
                    entity_type="communication", entity_id=comm.id, after_json={"outcome": outcome}))
    await db.flush()
