"""Procurement, award and fee tracking. All rules here are enforced in code.

The request for quotes:
- is drafted by an operator and cannot be issued until the buyer has approved
  it through their own secure link AND an operator approval request is approved;
- any edit after the buyer approved clears that approval.

Bids:
- each invited company has its own secret link; only the hash is stored;
- a supplier can read and change only its own bid, and only before the deadline;
- bids are sealed: operators see who has submitted, never amounts, until the
  deadline has passed;
- questions are private to the asker until an operator publishes the answer,
  and published answers never name the asker.

Award and fees:
- the award is the buyer's decision; an operator records it and a second
  approval is required before it takes effect; nothing is ever auto-awarded;
- fee amounts are computed here from the agreed terms, never by a model;
- this system records fee states. It does not invoice or take payment.
"""

from __future__ import annotations

import hashlib
import secrets
import statistics
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.models import (
    AuditLog,
    Bid,
    BidEvaluation,
    Clarification,
    Company,
    Contact,
    Development,
    Invitation,
    MarketplaceCategory,
    Opportunity,
    ProcurementEvent,
    ProcurementRequirement,
    RevenueRecord,
    Transaction,
)
from insani_api.services import approval_service, opportunity_state

ISSUE_CATEGORY = "procurement.issue_rfq"
AWARD_CATEGORY = "procurement.record_award"
BUYER_LINK_DAYS = 14
INVITE_GRACE_DAYS = 30
EDITABLE = ("draft", "awaiting_buyer", "buyer_approved")
INVITABLE_STATUSES = ("interested", "qualified", "active_participant")
START_STAGES = ("buyer_authorization_obtained", "procurement_preparation")
DECLARATIONS = {
    "insured": "Carries commercial general liability insurance",
    "wcb_clearance": "Can provide a current workers' compensation clearance",
    "bonding_available": "Can provide bonding if required",
}
DEFAULT_REQUIREMENTS = (
    "Total price in Canadian dollars, excluding HST.\n"
    "What is included and what is excluded.\n"
    "How long the price is valid.\n"
    "Confirmation of insurance and workers' compensation clearance."
)


class ProcurementError(Exception):
    """A rule was not met. The message is safe to show an operator."""


class Gone(Exception):
    """The deadline has passed."""


class Forbidden(Exception):
    """The link is not valid for this."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def new_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _audit(event: ProcurementEvent, action: str, user_id=None, **after) -> AuditLog:
    return AuditLog(organization_id=event.organization_id, actor_user_id=user_id, action=action,
                    entity_type="procurement_event", entity_id=event.id, after_json=after)


async def context(db: AsyncSession, event: ProcurementEvent) -> dict[str, str]:
    """Project and trade a request for quotes is about."""
    dev, cat = (
        await db.execute(
            select(Development, MarketplaceCategory)
            .join(ProcurementRequirement, ProcurementRequirement.development_id == Development.id)
            .join(MarketplaceCategory, MarketplaceCategory.id == ProcurementRequirement.marketplace_category_id)
            .join(Opportunity, Opportunity.requirement_id == ProcurementRequirement.id)
            .where(Opportunity.id == event.opportunity_id)
        )
    ).one()
    return {"project_name": dev.name, "project_address": dev.address or "", "trade": cat.name}


# ── Drafting and buyer sign-off ─────────────────────────────────────
async def set_buyer(db: AsyncSession, opp: Opportunity, company_id: uuid.UUID, contact_id: uuid.UUID | None, user_id) -> None:
    company = (
        await db.execute(select(Company).where(Company.id == company_id, Company.organization_id == opp.organization_id))
    ).scalar_one_or_none()
    if company is None:
        raise ProcurementError("Buyer company not found")
    if contact_id and (
        await db.execute(select(Contact.id).where(Contact.id == contact_id, Contact.company_id == company.id))
    ).first() is None:
        raise ProcurementError("That contact does not belong to the buyer company")
    req = (await db.execute(select(ProcurementRequirement).where(ProcurementRequirement.id == opp.requirement_id))).scalar_one()
    req.buyer_company_id, req.buyer_contact_id = company.id, contact_id
    db.add(AuditLog(organization_id=opp.organization_id, actor_user_id=user_id, action="opportunity.buyer_set",
                    entity_type="opportunity", entity_id=opp.id, after_json={"company": company.legal_name}))
    await db.flush()


# ── The buyer's own confirmation of the need ────────────────────────
CONFIRM_LINK_DAYS = 30
CONFIRM_FROM_STAGES = ("matched", "pending_verification", "buyer_contacted")
BUYER_RESPONSES = {
    "authorized": "Yes, we need this, and you may collect quotes for us",
    "need_only": "Yes, we need this, but do not collect quotes yet",
    "not_needed": "No, we do not need this",
}


async def confirmation_link(db: AsyncSession, opp: Opportunity, user_id) -> str:
    """A fresh private link on which the buyer says whether the inferred need is real. Returned once."""
    req = (await db.execute(select(ProcurementRequirement).where(ProcurementRequirement.id == opp.requirement_id))).scalar_one()
    if req.buyer_company_id is None:
        raise ProcurementError("Set the buyer for this opportunity first")
    if req.buyer_response:
        raise ProcurementError("The buyer has already answered")
    if opp.stage not in CONFIRM_FROM_STAGES:
        raise ProcurementError("A confirmation link can be created once companies have been ranked for this opportunity")
    raw, req.buyer_token_hash = new_token()
    req.buyer_token_expires_at = _now() + timedelta(days=CONFIRM_LINK_DAYS)
    for stage in ("pending_verification", "buyer_contacted"):
        if opp.stage in ("matched", "pending_verification") and opp.stage != stage:
            await opportunity_state.transition(db, opp, stage, actor_user_id=user_id, note="Buyer confirmation link created")
    db.add(AuditLog(organization_id=opp.organization_id, actor_user_id=user_id, action="opportunity.buyer_link_created",
                    entity_type="opportunity", entity_id=opp.id))
    await db.flush()
    return raw


async def requirement_for_buyer(db: AsyncSession, token: str) -> tuple[ProcurementRequirement, Opportunity]:
    found = (
        await db.execute(
            select(ProcurementRequirement, Opportunity)
            .join(Opportunity, Opportunity.requirement_id == ProcurementRequirement.id)
            .where(ProcurementRequirement.buyer_token_hash == hash_token(token))
            .with_for_update(of=ProcurementRequirement)
        )
    ).first() if token else None
    if found is None or not found[0].buyer_token_expires_at or found[0].buyer_token_expires_at < _now():
        raise Forbidden("This link is not valid or has expired")
    return found


async def buyer_respond(db: AsyncSession, req: ProcurementRequirement, opp: Opportunity, *, response: str, name: str, note: str) -> bool:
    """Record the buyer's answer. Returns False if they had already answered (nothing changes)."""
    if req.buyer_response:
        return False
    if response not in BUYER_RESPONSES:
        raise ProcurementError("Unknown answer")
    req.buyer_response, req.buyer_responder_name = response, name.strip()[:255]
    req.buyer_response_note, req.buyer_responded_at = note.strip()[:4000], _now()
    said = f"{req.buyer_responder_name} answered on the buyer confirmation page: {BUYER_RESPONSES[response]}"
    if response == "not_needed":
        await opportunity_state.transition(db, opp, "disqualified", note=said)
    else:
        # No longer an inference: the named buyer confirmed it directly.
        req.requirement_tier = opp.confidence = "confirmed"
        if opp.stage == "buyer_contacted":
            await opportunity_state.transition(db, opp, "demand_verified", note=said)
        if response == "authorized" and opp.stage == "demand_verified":
            await opportunity_state.transition(db, opp, "buyer_authorization_obtained", note=said)
    db.add(AuditLog(organization_id=opp.organization_id, action="opportunity.buyer_responded", entity_type="opportunity",
                    entity_id=opp.id, after_json={"response": response, "by": req.buyer_responder_name}, note=said[:500]))
    await db.flush()
    return True


async def create_event(db: AsyncSession, opp: Opportunity, user_id) -> ProcurementEvent:
    if opp.stage not in START_STAGES:
        raise ProcurementError(
            "A request for quotes can only be started once the buyer has authorized it "
            "(stage “buyer authorization obtained”)"
        )
    req = (await db.execute(select(ProcurementRequirement).where(ProcurementRequirement.id == opp.requirement_id))).scalar_one()
    if req.buyer_company_id is None:
        raise ProcurementError("Set the buyer for this opportunity first")
    if (await db.execute(select(ProcurementEvent.id).where(ProcurementEvent.opportunity_id == opp.id))).first():
        raise ProcurementError("This opportunity already has a request for quotes")
    event = ProcurementEvent(
        organization_id=opp.organization_id, opportunity_id=opp.id, event_type="rfq", title=f"Request for quotes: {opp.title}"[:500],
        scope_summary="", requirements_text=DEFAULT_REQUIREMENTS, status="draft",
    )
    db.add(event)
    await db.flush()
    if opp.stage == "buyer_authorization_obtained":
        await opportunity_state.transition(db, opp, "procurement_preparation", actor_user_id=user_id)
    db.add(_audit(event, "procurement.created", user_id))
    await db.flush()
    return event


async def edit_event(db: AsyncSession, event: ProcurementEvent, changes: dict[str, Any], user_id) -> None:
    if event.status not in EDITABLE:
        raise ProcurementError("This request has been issued and can no longer be edited")
    for key in ("title", "scope_summary", "requirements_text", "submission_deadline"):
        if key in changes and changes[key] is not None:
            setattr(event, key, changes[key])
    if event.buyer_approved_at is not None:
        # The buyer approved a different text; their approval no longer applies.
        event.buyer_approved_at, event.buyer_approver_name, event.status = None, "", "draft"
    db.add(_audit(event, "procurement.edited", user_id, fields=sorted(k for k, v in changes.items() if v is not None)))
    await db.flush()


async def void_buyer_approval(db: AsyncSession, event: ProcurementEvent, user_id, why: str) -> None:
    """The buyer approved a different package (text or files); their approval no longer applies."""
    if event.buyer_approved_at is not None:
        event.buyer_approved_at, event.buyer_approver_name, event.status = None, "", "draft"
        db.add(_audit(event, "procurement.buyer_approval_voided", user_id, reason=why))
        await db.flush()


def _ready_problems(event: ProcurementEvent, invitations: int | None = None) -> list[str]:
    problems = []
    if len(event.scope_summary.strip()) < 20:
        problems.append("Describe the scope of work")
    if event.submission_deadline is None or event.submission_deadline <= _now():
        problems.append("Set a closing date in the future")
    if invitations == 0:
        problems.append("Invite at least one company")
    return problems


async def buyer_link(db: AsyncSession, event: ProcurementEvent, user_id) -> str:
    """A fresh buyer sign-off token (any earlier one stops working). Returned once."""
    if event.status not in ("draft", "awaiting_buyer"):
        raise ProcurementError("The buyer has already approved this request" if event.buyer_approved_at else "Not available now")
    if problems := _ready_problems(event):
        raise ProcurementError("; ".join(problems))
    raw, event.buyer_token_hash = new_token()
    event.buyer_token_expires_at = _now() + timedelta(days=BUYER_LINK_DAYS)
    event.status, event.buyer_change_request = "awaiting_buyer", ""
    db.add(_audit(event, "procurement.buyer_link_created", user_id))
    await db.flush()
    return raw


async def event_for_buyer(db: AsyncSession, token: str) -> ProcurementEvent:
    event = (
        await db.execute(
            select(ProcurementEvent).where(ProcurementEvent.buyer_token_hash == hash_token(token)).with_for_update()
        )
    ).scalar_one_or_none() if token else None
    if event is None or not event.buyer_token_expires_at or event.buyer_token_expires_at < _now():
        raise Forbidden("This link is not valid or has expired")
    return event


async def buyer_approve(db: AsyncSession, event: ProcurementEvent, name: str) -> bool:
    """Returns True the first time; later calls change nothing (idempotent)."""
    if event.buyer_approved_at is not None:
        return False
    if event.status != "awaiting_buyer":
        raise ProcurementError("This request is not awaiting your approval")
    event.buyer_approved_at, event.buyer_approver_name, event.status = _now(), name.strip()[:255], "buyer_approved"
    db.add(_audit(event, "procurement.buyer_approved", approver=event.buyer_approver_name))
    await db.flush()
    return True


async def buyer_request_changes(db: AsyncSession, event: ProcurementEvent, name: str, note: str) -> None:
    if event.status != "awaiting_buyer":
        raise ProcurementError("This request is not awaiting your approval")
    event.status, event.buyer_change_request = "draft", f"{name.strip()[:255]}: {note.strip()[:4000]}"
    db.add(_audit(event, "procurement.buyer_requested_changes", by=name.strip()[:255]))
    await db.flush()


# ── Invitations and issue ───────────────────────────────────────────
async def invite(db: AsyncSession, event: ProcurementEvent, company_ids: list[uuid.UUID], user_id) -> int:
    if event.status not in EDITABLE:
        raise ProcurementError("Companies can only be invited before the request is issued")
    companies = (
        await db.execute(
            select(Company).where(Company.id.in_(company_ids), Company.organization_id == event.organization_id)
        )
    ).scalars().all()
    if len(companies) != len(set(company_ids)):
        raise ProcurementError("One of those companies was not found")
    # Only companies that have said they are interested are invited to bid.
    cold = [c.legal_name for c in companies if c.participation_status not in INVITABLE_STATUSES]
    if cold:
        raise ProcurementError(
            "Only companies marked interested, qualified or active participant can be invited: " + ", ".join(cold)
        )
    have = set(
        (await db.execute(select(Invitation.company_id).where(Invitation.procurement_event_id == event.id))).scalars()
    )
    added = 0
    for company in companies:
        if company.id in have:
            continue
        db.add(Invitation(procurement_event_id=event.id, company_id=company.id, token_hash=new_token()[1],
                          expires_at=_now() + timedelta(days=365), status="invited"))
        added += 1
    db.add(_audit(event, "procurement.invited", user_id, companies=[c.legal_name for c in companies]))
    await db.flush()
    return added


async def propose_issue(db: AsyncSession, event: ProcurementEvent, user_id) -> uuid.UUID:
    if event.status != "buyer_approved":
        raise ProcurementError("The buyer must approve this request before it can be issued")
    invited = (
        await db.execute(
            select(Company.legal_name).join(Invitation, Invitation.company_id == Company.id)
            .where(Invitation.procurement_event_id == event.id).order_by(Company.legal_name)
        )
    ).scalars().all()
    if problems := _ready_problems(event, len(invited)):
        raise ProcurementError("; ".join(problems))
    pending = (
        await db.execute(
            select(func.count()).select_from(approval_service.ApprovalRequest).where(
                approval_service.ApprovalRequest.target_id == event.id,
                approval_service.ApprovalRequest.category == ISSUE_CATEGORY,
                approval_service.ApprovalRequest.status == "pending",
            )
        )
    ).scalar_one()
    if pending:
        raise ProcurementError("Issuing this request is already waiting in Approvals")
    req = await approval_service.propose(
        db,
        approval_service.ProposeArgs(
            organization_id=event.organization_id, category=ISSUE_CATEGORY,
            proposed_action={"title": event.title, "closes": event.submission_deadline.isoformat(),
                             "invited": invited, "scope": event.scope_summary[:2000]},
            supporting_evidence={"buyer_approved_by": event.buyer_approver_name,
                                 "buyer_approved_at": event.buyer_approved_at.isoformat()},
            affected_parties=invited, risk_flags=[], target_type="procurement_event", target_id=event.id,
        ),
    )
    db.add(_audit(event, "procurement.issue_proposed", user_id))
    return req.id


async def issue(db: AsyncSession, event: ProcurementEvent) -> dict:
    """Runs when the issue approval is approved."""
    if event.status != "buyer_approved" or event.buyer_approved_at is None:
        raise ProcurementError("The buyer's approval is missing or was withdrawn by a later edit")
    count = (
        await db.execute(select(func.count()).select_from(Invitation).where(Invitation.procurement_event_id == event.id))
    ).scalar_one()
    if problems := _ready_problems(event, count):
        raise ProcurementError("; ".join(problems))
    opp = (await db.execute(select(Opportunity).where(Opportunity.id == event.opportunity_id))).scalar_one()
    event.status, event.issued_at = "issued", _now()
    for inv in (await db.execute(select(Invitation).where(Invitation.procurement_event_id == event.id))).scalars():
        inv.expires_at = event.submission_deadline + timedelta(days=INVITE_GRACE_DAYS)
    await db.flush()
    await opportunity_state.transition(db, opp, "tender_issued", note="Buyer-approved request issued")
    return {"issued": True, "invitations": count}


async def invitation_link(db: AsyncSession, event: ProcurementEvent, invitation_id: uuid.UUID, user_id) -> str:
    """A fresh link for one supplier (the previous one stops working). Returned once."""
    if event.status != "issued":
        raise ProcurementError("Supplier links exist only once the request has been issued")
    inv = (
        await db.execute(select(Invitation).where(Invitation.id == invitation_id, Invitation.procurement_event_id == event.id))
    ).scalar_one_or_none()
    if inv is None:
        raise ProcurementError("Invitation not found")
    raw, inv.token_hash = new_token()
    db.add(_audit(event, "procurement.supplier_link_created", user_id, invitation_id=str(inv.id)))
    await db.flush()
    return raw


# ── Supplier side (reached only through an invitation token) ────────
async def invitation_for(db: AsyncSession, token: str) -> tuple[Invitation, ProcurementEvent]:
    found = (
        await db.execute(
            select(Invitation, ProcurementEvent)
            .join(ProcurementEvent, ProcurementEvent.id == Invitation.procurement_event_id)
            .where(Invitation.token_hash == hash_token(token))
            .with_for_update(of=Invitation)
        )
    ).first() if token else None
    if found is None or found[0].expires_at < _now() or found[1].status not in ("issued", "closed"):
        raise Forbidden("This link is not valid or has expired")
    return found


def is_open(event: ProcurementEvent) -> bool:
    return event.status == "issued" and event.submission_deadline is not None and _now() < event.submission_deadline


async def own_bid(db: AsyncSession, inv: Invitation) -> Bid | None:
    return (
        await db.execute(
            select(Bid).where(Bid.procurement_event_id == inv.procurement_event_id, Bid.company_id == inv.company_id)
        )
    ).scalar_one_or_none()


async def submit_bid(db: AsyncSession, inv: Invitation, event: ProcurementEvent, data: dict[str, Any]) -> Bid:
    if not is_open(event):
        raise Gone("The closing date has passed; bids can no longer be submitted or changed")
    bid = await own_bid(db, inv)
    if bid is None:
        bid = Bid(procurement_event_id=event.id, company_id=inv.company_id, status="submitted", payload_json={})
        db.add(bid)
    revisions = int((bid.payload_json or {}).get("revisions", 0)) + (1 if bid.submitted_at else 0)
    bid.total_price, bid.submitted_at, bid.status = data["total_price"], _now(), "submitted"
    bid.payload_json = {
        "inclusions": data.get("inclusions", ""), "exclusions": data.get("exclusions", ""),
        "notes": data.get("notes", ""), "validity_days": data.get("validity_days"),
        "declarations": {k: bool((data.get("declarations") or {}).get(k)) for k in DECLARATIONS},
        "submitted_by": data.get("submitted_by", ""), "revisions": revisions,
    }
    inv.status, inv.responded_at = "submitted", _now()
    db.add(_audit(event, "procurement.bid_submitted", invitation_id=str(inv.id), revision=revisions))
    await db.flush()
    return bid


async def decline(db: AsyncSession, inv: Invitation, event: ProcurementEvent) -> None:
    if not is_open(event):
        raise Gone("The closing date has passed")
    if await own_bid(db, inv):
        raise ProcurementError("A bid has already been submitted on this invitation")
    inv.status, inv.responded_at = "declined", _now()
    await db.flush()


async def ask(db: AsyncSession, inv: Invitation, event: ProcurementEvent, question: str) -> None:
    if not is_open(event):
        raise Gone("The closing date has passed")
    db.add(Clarification(procurement_event_id=event.id, invitation_id=inv.id, question=question.strip()[:4000]))
    await db.flush()


async def answer(db: AsyncSession, event: ProcurementEvent, clarification_id: uuid.UUID, text: str, publish: bool, user_id) -> None:
    c = (
        await db.execute(
            select(Clarification).where(Clarification.id == clarification_id, Clarification.procurement_event_id == event.id)
        )
    ).scalar_one_or_none()
    if c is None:
        raise ProcurementError("Question not found")
    c.answer, c.answered_at, c.published = text.strip()[:4000], _now(), publish
    db.add(_audit(event, "procurement.question_answered", user_id, published=publish))
    await db.flush()


# ── Closing, evaluation, award ──────────────────────────────────────
async def close(db: AsyncSession, event: ProcurementEvent, user_id) -> int:
    if event.status != "issued":
        raise ProcurementError("Only an issued request can be closed")
    if event.submission_deadline and _now() < event.submission_deadline:
        raise ProcurementError("The closing date has not passed yet")
    bids = (await db.execute(select(func.count()).select_from(Bid).where(Bid.procurement_event_id == event.id))).scalar_one()
    event.status, event.closed_at = "closed", _now()
    db.add(_audit(event, "procurement.closed", user_id, bids=bids))
    await db.flush()
    if bids:
        opp = (await db.execute(select(Opportunity).where(Opportunity.id == event.opportunity_id))).scalar_one()
        await opportunity_state.transition(db, opp, "bids_received", actor_user_id=user_id)
    return bids


def compare(bids: list[tuple[Bid, str]]) -> tuple[dict, list[dict], str]:
    """Deterministic comparison. Returns (comparison, shortlist, recommendation text)."""
    prices = [float(b.total_price) for b, _ in bids if b.total_price is not None]
    median = statistics.median(prices) if prices else None
    rows = []
    for bid, name in bids:
        p = bid.payload_json or {}
        price = float(bid.total_price) if bid.total_price is not None else None
        missing = [label for key, label in DECLARATIONS.items() if key != "bonding_available" and not (p.get("declarations") or {}).get(key)]
        flags = [f"Not confirmed: {m}" for m in missing]
        if price is not None and median and len(prices) >= 3 and price < 0.7 * median:
            flags.append("More than 30% below the median bid; check the scope was understood")
        if (p.get("exclusions") or "").strip():
            flags.append("Lists exclusions; compare scope before comparing price")
        rows.append({
            "bid_id": str(bid.id), "company": name, "total_price": price,
            "vs_median_pct": round((price / median - 1) * 100, 1) if price is not None and median else None,
            "validity_days": p.get("validity_days"), "exclusions": p.get("exclusions", ""),
            "inclusions": p.get("inclusions", ""), "complete": not missing, "flags": flags,
        })
    rows.sort(key=lambda r: (not r["complete"], r["total_price"] if r["total_price"] is not None else float("inf"), r["company"]))
    shortlist = [{"bid_id": r["bid_id"], "company": r["company"], "total_price": r["total_price"]} for r in rows if r["complete"]][:3]
    if not rows:
        text = "No bids were received."
    elif not shortlist:
        text = "No bid confirmed both insurance and workers' compensation clearance. Ask bidders to confirm before comparing price."
    else:
        text = (
            f"{len(rows)} bid(s) received, {sum(r['complete'] for r in rows)} complete. Lowest complete bid: "
            f"{shortlist[0]['company']} at ${shortlist[0]['total_price']:,.2f}. Price is one factor only; scope, "
            "exclusions and flags are listed for each bid. The award decision belongs to the buyer."
        )
    return {"median_price": median, "bids": rows}, shortlist, text


async def evaluate(db: AsyncSession, event: ProcurementEvent, agent_run_id=None) -> BidEvaluation:
    if event.status != "closed":
        raise ProcurementError("Bids are sealed until the request is closed")
    bids = (
        await db.execute(
            select(Bid, Company.legal_name).join(Company, Company.id == Bid.company_id)
            .where(Bid.procurement_event_id == event.id)
        )
    ).all()
    comparison, shortlist, text = compare([(b, n) for b, n in bids])
    ev = (await db.execute(select(BidEvaluation).where(BidEvaluation.procurement_event_id == event.id))).scalar_one_or_none()
    if ev is None:
        ev = BidEvaluation(procurement_event_id=event.id)
        db.add(ev)
    ev.comparison_json, ev.shortlist_json, ev.recommendation_text, ev.created_by_agent_run_id = comparison, shortlist, text, agent_run_id
    await db.flush()
    opp = (await db.execute(select(Opportunity).where(Opportunity.id == event.opportunity_id))).scalar_one()
    if opp.stage == "bids_received":
        await opportunity_state.transition(db, opp, "evaluation_completed", note="Bid comparison prepared")
    return ev


async def propose_award(db: AsyncSession, event: ProcurementEvent, *, bid_id: uuid.UUID, decided_by: str, note: str, user_id) -> uuid.UUID:
    """Record the buyer's decision. Takes effect only when the approval is approved."""
    opp = (await db.execute(select(Opportunity).where(Opportunity.id == event.opportunity_id))).scalar_one()
    if event.status != "closed" or opp.stage != "evaluation_completed":
        raise ProcurementError("An award can be recorded only after bidding has closed and the bids have been compared")
    found = (
        await db.execute(
            select(Bid, Company.legal_name).join(Company, Company.id == Bid.company_id)
            .where(Bid.id == bid_id, Bid.procurement_event_id == event.id)
        )
    ).first()
    if found is None:
        raise ProcurementError("That bid does not belong to this request")
    if not decided_by.strip():
        raise ProcurementError("Name the person at the buyer who made the decision")
    bid, company = found
    req = await approval_service.propose(
        db,
        approval_service.ProposeArgs(
            organization_id=event.organization_id, category=AWARD_CATEGORY,
            proposed_action={"award_to": company, "value": float(bid.total_price), "bid_id": str(bid.id),
                             "decided_by": decided_by.strip()[:255], "note": note.strip()[:2000]},
            supporting_evidence={"request": event.title, "rule": "The buyer decides the award; this records their decision."},
            affected_parties=[company], risk_flags=[], target_type="procurement_event", target_id=event.id,
        ),
    )
    await opportunity_state.transition(db, opp, "award_pending", actor_user_id=user_id)
    return req.id


async def record_award(db: AsyncSession, event: ProcurementEvent, action: dict) -> dict:
    """Runs when the award approval is approved."""
    opp = (await db.execute(select(Opportunity).where(Opportunity.id == event.opportunity_id))).scalar_one()
    bid = (
        await db.execute(select(Bid).where(Bid.id == uuid.UUID(action["bid_id"]), Bid.procurement_event_id == event.id))
    ).scalar_one_or_none()
    if bid is None or opp.stage != "award_pending":
        raise ProcurementError("This award can no longer be recorded")
    if (await db.execute(select(Transaction.id).where(Transaction.opportunity_id == opp.id))).first():
        raise ProcurementError("An award is already recorded for this opportunity")
    tx = Transaction(opportunity_id=opp.id, winning_bid_id=bid.id, awarded_at=_now(), awarded_value=bid.total_price,
                     decided_by=action.get("decided_by", ""), decision_note=action.get("note", ""), status="awarded")
    db.add(tx)
    bid.status = "awarded"
    await db.flush()
    await opportunity_state.transition(db, opp, "contract_awarded", note=f"Buyer decision recorded ({tx.decided_by})")
    return {"awarded": True, "value": float(bid.total_price)}


async def withdraw_award(db: AsyncSession, event: ProcurementEvent) -> None:
    """Runs when the award approval is rejected: back to choosing."""
    opp = (await db.execute(select(Opportunity).where(Opportunity.id == event.opportunity_id))).scalar_one()
    if opp.stage == "award_pending":
        opp.stage = "evaluation_completed"
        db.add(AuditLog(organization_id=opp.organization_id, action="opportunity.award_withdrawn",
                        entity_type="opportunity", entity_id=opp.id, before_json={"stage": "award_pending"},
                        after_json={"stage": "evaluation_completed"}))


# ── Fees ────────────────────────────────────────────────────────────
async def _tx(db: AsyncSession, opp: Opportunity) -> Transaction:
    tx = (await db.execute(select(Transaction).where(Transaction.opportunity_id == opp.id))).scalar_one_or_none()
    if tx is None or tx.awarded_at is None:
        raise ProcurementError("No award is recorded for this opportunity")
    return tx


async def revenue_for(db: AsyncSession, opp: Opportunity) -> RevenueRecord | None:
    tx = (await db.execute(select(Transaction).where(Transaction.opportunity_id == opp.id))).scalar_one_or_none()
    if tx is None:
        return None
    return (await db.execute(select(RevenueRecord).where(RevenueRecord.transaction_id == tx.id))).scalars().first()


async def set_fee_agreement(db: AsyncSession, opp: Opportunity, *, fee_model: str, pct: Decimal | None,
                            fee: Decimal | None, note: str, user_id) -> RevenueRecord:
    tx = await _tx(db, opp)
    if fee_model == "percentage" and (pct is None or not 0 < pct <= 100):
        raise ProcurementError("Give the agreed percentage (above 0, up to 100)")
    if fee_model == "fixed" and (fee is None or fee <= 0):
        raise ProcurementError("Give the agreed fee amount")
    if fee_model not in ("percentage", "fixed"):
        raise ProcurementError("Fee model must be percentage or fixed")
    if not note.strip():
        raise ProcurementError("Say who agreed to this fee and when; it is the record of the agreement")
    rev = await revenue_for(db, opp)
    if rev is None:
        rev = RevenueRecord(transaction_id=tx.id, fee_model=fee_model)
        db.add(rev)
    elif rev.state not in ("pending_agreement", "agreed"):
        raise ProcurementError("The fee has already been marked earned and cannot be renegotiated here")
    rev.fee_model, rev.agreed_pct, rev.agreed_fee = fee_model, pct if fee_model == "percentage" else None, fee if fee_model == "fixed" else None
    rev.agreement_note, rev.state = note.strip()[:4000], "agreed"
    db.add(AuditLog(organization_id=opp.organization_id, actor_user_id=user_id, action="fee.agreed", entity_type="opportunity",
                    entity_id=opp.id, after_json={"fee_model": fee_model, "pct": str(pct) if pct else None, "fee": str(fee) if fee else None}))
    await db.flush()
    return rev


def fee_amount(rev: RevenueRecord, awarded_value: Decimal) -> Decimal:
    if rev.fee_model == "percentage":
        return (Decimal(awarded_value) * Decimal(rev.agreed_pct) / 100).quantize(Decimal("0.01"))
    return Decimal(rev.agreed_fee).quantize(Decimal("0.01"))


async def advance_fee(db: AsyncSession, opp: Opportunity, step: str, reference: str, user_id) -> RevenueRecord:
    """step: earned | invoiced | collected. Each needs the one before it."""
    tx = await _tx(db, opp)
    rev = await revenue_for(db, opp)
    if rev is None or rev.state == "pending_agreement":
        raise ProcurementError("Record the fee agreement first")
    need = {"earned": "agreed", "invoiced": "earned", "collected": "invoiced"}.get(step)
    if need is None or rev.state != need:
        raise ProcurementError(f"The fee is “{rev.state.replace('_', ' ')}”; it cannot be marked {step} now")
    now = _now()
    if step == "earned":
        rev.earned_amount, rev.earned_at, rev.state = fee_amount(rev, tx.awarded_value), now, "earned"
        stage = "fee_earned"
    elif step == "invoiced":
        rev.invoiced_at, rev.state, stage = now, "invoiced", "fee_invoiced"
    else:
        if not reference.strip():
            raise ProcurementError("Give the payment reference (for example the deposit or transfer number)")
        rev.collected_at, rev.collection_reference, rev.state, stage = now, reference.strip()[:255], "collected", "revenue_collected"
    await db.flush()
    await opportunity_state.transition(db, opp, stage, actor_user_id=user_id)
    return rev
