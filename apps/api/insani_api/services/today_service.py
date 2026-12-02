"""The operator's next actions, most valuable first. Deterministic; nothing here uses a model.

Each item says what is waiting, why it matters, and where to click. The list is
recomputed on every request from the current state, so it cannot go stale.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.models import (
    ApprovalRequest,
    Bid,
    BidEvaluation,
    Communication,
    Company,
    CompanyInterest,
    Contact,
    Development,
    DuplicateCandidate,
    Invitation,
    Opportunity,
    OpportunityMatch,
    ProcurementEvent,
    ProcurementRequirement,
)

FOLLOW_UP_DAYS = 7
CLOSING_SOON_DAYS = 3
ACTIVE = ("discovered", "researched", "matched", "pending_verification", "buyer_contacted", "demand_verified")


def _item(priority: int, kind: str, title: str, why: str, href: str, count: int = 1, **extra) -> dict:
    return {"priority": priority, "kind": kind, "title": title, "why": why, "href": href, "count": count, **extra}


async def build(db: AsyncSession, org: uuid.UUID) -> list[dict]:
    now = datetime.now(timezone.utc)
    items: list[dict] = []
    count = lambda stmt: db.execute(select(func.count()).select_from(stmt.subquery()))  # noqa: E731

    # 1. Things only the operator can release.
    n = (await count(select(ApprovalRequest.id).where(ApprovalRequest.organization_id == org, ApprovalRequest.status == "pending"))).scalar_one()
    if n:
        items.append(_item(1, "approvals", f"{n} item(s) waiting for your approval", "Nothing goes out until you decide.", "/approvals", n))

    # 2. Requests for quotes at a step that needs a person.
    events = (
        await db.execute(
            select(ProcurementEvent, Opportunity.stage).join(Opportunity, Opportunity.id == ProcurementEvent.opportunity_id)
            .where(ProcurementEvent.organization_id == org, ProcurementEvent.status != "cancelled")
        )
    ).all()
    for event, stage in events:
        href = f"/procurement/{event.id}"
        if event.status == "draft":
            items.append(_item(2, "rfq_draft", f"Finish the request: {event.title}", "The buyer has authorized quotes. Complete the scope and send them the sign-off link.", href))
        elif event.status == "buyer_approved":
            items.append(_item(2, "rfq_issue", f"Issue to suppliers: {event.title}", "The buyer has signed off. Invite companies and issue.", href))
        elif event.status == "issued" and event.submission_deadline:
            bids = (await count(select(Bid.id).where(Bid.procurement_event_id == event.id))).scalar_one()
            invited = (await count(select(Invitation.id).where(Invitation.procurement_event_id == event.id))).scalar_one()
            if event.submission_deadline <= now:
                items.append(_item(2, "rfq_close", f"Close bidding: {event.title}", f"The closing time has passed with {bids} bid(s) in.", href))
            elif event.submission_deadline - now <= timedelta(days=CLOSING_SOON_DAYS) and bids < invited:
                items.append(_item(3, "rfq_nudge", f"Closing soon: {event.title}", f"{bids} of {invited} invited companies have bid. Remind the others.", href))
        elif event.status == "closed":
            has_eval = (await db.execute(select(BidEvaluation.id).where(BidEvaluation.procurement_event_id == event.id))).first()
            if not has_eval:
                items.append(_item(2, "rfq_compare", f"Compare bids: {event.title}", "Bidding has closed and the bids are open.", href))
            elif stage == "evaluation_completed":
                items.append(_item(2, "rfq_award", f"Record the buyer's choice: {event.title}", "Bids are compared. Send the comparison to the buyer and record who they chose.", href))
            elif stage in ("contract_awarded", "fee_earned", "fee_invoiced"):
                items.append(_item(3, "fee", f"Fee step outstanding: {event.title}", f"The opportunity is at “{stage.replace('_', ' ')}”.", href))

    # 3. Messages you approved but have not sent, and sent messages with no answer.
    n = (await count(select(Communication.id).where(Communication.organization_id == org, Communication.status == "approved"))).scalar_one()
    if n:
        items.append(_item(3, "send", f"{n} approved message(s) not yet sent", "Copy each one, send it from your email, and mark it sent.", "/outreach", n))
    n = (
        await count(
            select(Communication.id).where(
                Communication.organization_id == org, Communication.status == "sent", Communication.reply_outcome == "",
                Communication.sent_at < now - timedelta(days=FOLLOW_UP_DAYS),
            )
        )
    ).scalar_one()
    if n:
        items.append(_item(4, "follow_up", f"{n} message(s) unanswered for over a week", "Follow up, or log the reply if one came by phone or email.", "/outreach", n))

    # 4. Companies that said yes but have not been invited to anything.
    n = (
        await count(
            select(CompanyInterest.company_id).join(Company, Company.id == CompanyInterest.company_id)
            .where(Company.organization_id == org, CompanyInterest.response == "interested").distinct()
        )
    ).scalar_one()
    if n:
        items.append(_item(4, "interested", f"{n} compan{'y has' if n == 1 else 'ies have'} said they want work", "They answered on their own page. Their answers already rank them first.", "/companies?participation_status=interested", n))

    # 5. The biggest projects where nobody has asked the developer yet.
    hot = (
        await db.execute(
            select(Development.id, Development.name, func.count(Opportunity.id))
            .join(ProcurementRequirement, ProcurementRequirement.development_id == Development.id)
            .join(Opportunity, Opportunity.requirement_id == ProcurementRequirement.id)
            .where(Development.organization_id == org, Development.buyer_company_id.is_(None), Opportunity.stage.in_(ACTIVE))
            .group_by(Development.id, Development.name, Development.estimated_project_value_high)
            .order_by(Development.estimated_project_value_high.desc().nulls_last())
            .limit(5)
        )
    ).all()
    for dev_id, name, packages in hot:
        items.append(_item(5, "buyer_brief", f"Send the project brief for {name}",
                           f"{packages} package(s) inferred and ranked, but the developer has not been asked. Name the developer and send them one link.",
                           f"/developments?open={dev_id}", development_id=str(dev_id)))

    # 6. Companies that keep ranking near the top but that we know little about.
    top = (
        await db.execute(
            select(Company.id, Company.legal_name, func.count(OpportunityMatch.id).label("n"))
            .join(OpportunityMatch, OpportunityMatch.company_id == Company.id)
            .where(Company.organization_id == org, Company.research_status == "",
                   Company.participation_status.in_(("discovered", "researched")))
            .group_by(Company.id, Company.legal_name).order_by(func.count(OpportunityMatch.id).desc(), Company.legal_name).limit(10)
        )
    ).all()
    if top:
        items.append(_item(6, "research", f"Research the {len(top)} most-ranked unknown companies",
                           f"{top[0][1]} alone is shortlisted on {top[0][2]} opportunities, with no known location or contact.",
                           "/agents", len(top), company_ids=[str(c[0]) for c in top]))
    no_contact = (
        await count(
            select(Company.id).where(Company.organization_id == org, Company.research_status == "researched",
                                     ~Company.id.in_(select(Contact.company_id)))
        )
    ).scalar_one()
    if no_contact:
        items.append(_item(6, "contacts", f"{no_contact} researched compan{'y has' if no_contact == 1 else 'ies have'} no contact", "Add a contact so they can be sent their page.", "/companies?research_status=researched", no_contact))

    # 7. Housekeeping.
    n = (await count(select(DuplicateCandidate.id).where(DuplicateCandidate.organization_id == org, DuplicateCandidate.status == "pending"))).scalar_one()
    if n:
        items.append(_item(7, "duplicates", f"{n} possible duplicate record(s)", "Merging them improves every ranking.", "/review", n))
    return sorted(items, key=lambda i: (i["priority"], -i["count"], i["title"]))
