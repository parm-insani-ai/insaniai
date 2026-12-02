"""Requests for quotes, bids, awards and fees: the operator side and the public links."""


import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core.db import get_db
from insani_api.core.security import Principal, current_principal, require_writer
from insani_api.models import (
    Attachment,
    Bid,
    BidEvaluation,
    Clarification,
    Company,
    Invitation,
    Opportunity,
    ProcurementEvent,
    ProcurementRequirement,
    Transaction,
)
from insani_api.routers.auth import limiter
from insani_api.core.config import settings
from insani_api.services import attachment_service as files
from insani_api.services import orchestrator
from insani_api.services import procurement_service as ps

router = APIRouter(prefix="/v1", tags=["Procurement"])
public = APIRouter(prefix="/v1/public/procurement", tags=["Public links"])


# ── Shapes ──────────────────────────────────────────────────────────
class BuyerSet(BaseModel):
    company_id: uuid.UUID
    contact_id: Optional[uuid.UUID] = None


class EventEdit(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=500)
    scope_summary: Optional[str] = Field(default=None, max_length=20000)
    requirements_text: Optional[str] = Field(default=None, max_length=10000)
    submission_deadline: Optional[datetime] = None


class InviteRequest(BaseModel):
    company_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


class AnswerRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=4000)
    publish: bool = True


class AwardRequest(BaseModel):
    bid_id: uuid.UUID
    decided_by: str = Field(min_length=1, max_length=255)
    note: str = Field(default="", max_length=2000)


class FeeAgreement(BaseModel):
    fee_model: Literal["percentage", "fixed"]
    agreed_pct: Optional[Decimal] = Field(default=None, gt=0, le=100)
    agreed_fee: Optional[Decimal] = Field(default=None, gt=0, le=1_000_000_000)
    note: str = Field(min_length=1, max_length=4000)


class FeeStep(BaseModel):
    reference: str = Field(default="", max_length=255)


class BuyerAnswer(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    name: str = Field(min_length=2, max_length=255)
    response: Literal["authorized", "need_only", "not_needed"]
    note: str = Field(default="", max_length=4000)


class TokenBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class BuyerDecision(TokenBody):
    name: str = Field(min_length=2, max_length=255)
    note: str = Field(default="", max_length=4000)


class BidSubmission(TokenBody):
    total_price: Decimal = Field(gt=0, le=10_000_000_000, decimal_places=2)
    inclusions: str = Field(default="", max_length=5000)
    exclusions: str = Field(default="", max_length=5000)
    notes: str = Field(default="", max_length=5000)
    validity_days: Optional[int] = Field(default=None, ge=1, le=365)
    declarations: dict[str, bool] = Field(default_factory=dict, max_length=10)
    submitted_by: str = Field(min_length=2, max_length=255)


class Question(TokenBody):
    question: str = Field(min_length=5, max_length=4000)


def _fail(exc: Exception) -> HTTPException:
    if isinstance(exc, ps.Forbidden):
        return HTTPException(status.HTTP_403_FORBIDDEN, str(exc))
    if isinstance(exc, ps.Gone):
        return HTTPException(status.HTTP_410_GONE, str(exc))
    return HTTPException(status.HTTP_409_CONFLICT, str(exc))


# ── Operator side ───────────────────────────────────────────────────
async def _opp(db: AsyncSession, opp_id: uuid.UUID, p: Principal) -> Opportunity:
    opp = (
        await db.execute(
            select(Opportunity).where(Opportunity.id == opp_id, Opportunity.organization_id == p.organization_id).with_for_update()
        )
    ).scalar_one_or_none()
    if opp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return opp


async def _event(db: AsyncSession, event_id: uuid.UUID, p: Principal) -> ProcurementEvent:
    event = (
        await db.execute(
            select(ProcurementEvent)
            .where(ProcurementEvent.id == event_id, ProcurementEvent.organization_id == p.organization_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return event


async def _detail(db: AsyncSession, event: ProcurementEvent) -> dict:
    sealed = event.status != "closed"
    opp = (await db.execute(select(Opportunity).where(Opportunity.id == event.opportunity_id))).scalar_one()
    bids = {
        b.company_id: b for b in (await db.execute(select(Bid).where(Bid.procurement_event_id == event.id))).scalars()
    }
    invitations = (
        await db.execute(
            select(Invitation, Company.legal_name).join(Company, Company.id == Invitation.company_id)
            .where(Invitation.procurement_event_id == event.id).order_by(Company.legal_name)
        )
    ).all()
    questions = (
        await db.execute(
            select(Clarification).where(Clarification.procurement_event_id == event.id).order_by(Clarification.created_at)
        )
    ).scalars().all()
    evaluation = (
        await db.execute(select(BidEvaluation).where(BidEvaluation.procurement_event_id == event.id))
    ).scalar_one_or_none()
    tx = (await db.execute(select(Transaction).where(Transaction.opportunity_id == opp.id))).scalar_one_or_none()
    rev = await ps.revenue_for(db, opp)
    buyer = (
        await db.execute(
            select(Company.legal_name).join(ProcurementRequirement, ProcurementRequirement.buyer_company_id == Company.id)
            .where(ProcurementRequirement.id == opp.requirement_id)
        )
    ).scalar_one_or_none()
    return {
        "id": event.id, "opportunity_id": opp.id, "opportunity_stage": opp.stage, "title": event.title,
        "scope_summary": event.scope_summary, "requirements_text": event.requirements_text,
        "submission_deadline": event.submission_deadline, "status": event.status, "buyer": buyer or "",
        "buyer_approved_at": event.buyer_approved_at, "buyer_approver_name": event.buyer_approver_name,
        "buyer_change_request": event.buyer_change_request, "issued_at": event.issued_at, "closed_at": event.closed_at,
        "bids_sealed": sealed, **(await ps.context(db, event)),
        "attachments": [files.describe(a) for a in await files.listing(db, "procurement_event", event.id)],
        "invitations": [
            {"id": inv.id, "company_id": inv.company_id, "company": name, "status": inv.status,
             "has_bid": inv.company_id in bids,
             # Bid documents are sealed with the bid.
             "bid_attachments": [] if sealed or inv.company_id not in bids else
                                [files.describe(a) for a in await files.listing(db, "bid", bids[inv.company_id].id)],
             # Amounts stay hidden from everyone until bidding has closed.
             "bid_id": None if sealed or inv.company_id not in bids else bids[inv.company_id].id,
             "total_price": None if sealed or inv.company_id not in bids else bids[inv.company_id].total_price}
            for inv, name in invitations
        ],
        "questions": [
            {"id": q.id, "question": q.question, "answer": q.answer, "published": q.published, "answered_at": q.answered_at}
            for q in questions
        ],
        "evaluation": None if evaluation is None or sealed else {
            "comparison": evaluation.comparison_json, "shortlist": evaluation.shortlist_json,
            "summary": evaluation.recommendation_text,
        },
        "award": None if tx is None else {
            "awarded_at": tx.awarded_at, "awarded_value": tx.awarded_value, "decided_by": tx.decided_by,
            "winning_bid_id": tx.winning_bid_id,
        },
        "fee": None if rev is None else {
            "state": rev.state, "fee_model": rev.fee_model, "agreed_pct": rev.agreed_pct, "agreed_fee": rev.agreed_fee,
            "earned_amount": rev.earned_amount, "agreement_note": rev.agreement_note,
            "collection_reference": rev.collection_reference,
        },
    }


@router.put("/opportunities/{opp_id}/buyer", status_code=204)
async def set_buyer(opp_id: uuid.UUID, body: BuyerSet, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)):
    try:
        await ps.set_buyer(db, await _opp(db, opp_id, p), body.company_id, body.contact_id, p.user_id)
    except ps.ProcurementError as exc:
        raise _fail(exc)


@router.post("/opportunities/{opp_id}/procurement-event", status_code=201)
async def create_event(opp_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    try:
        event = await ps.create_event(db, await _opp(db, opp_id, p), p.user_id)
    except ps.ProcurementError as exc:
        raise _fail(exc)
    return await _detail(db, event)


@router.post("/opportunities/{opp_id}/buyer-confirmation-link")
async def buyer_confirmation_link(opp_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    """Returns the buyer's confirmation token once. Any earlier link stops working."""
    try:
        return {"buyer_token": await ps.confirmation_link(db, await _opp(db, opp_id, p), p.user_id)}
    except ps.ProcurementError as exc:
        raise _fail(exc)


@router.get("/opportunities/{opp_id}/buyer")
async def buyer_state(opp_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> dict:
    row = (
        await db.execute(
            select(ProcurementRequirement, Company.legal_name)
            .join(Opportunity, Opportunity.requirement_id == ProcurementRequirement.id)
            .outerjoin(Company, Company.id == ProcurementRequirement.buyer_company_id)
            .where(Opportunity.id == opp_id, Opportunity.organization_id == p.organization_id)
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    req, name = row
    return {"buyer": name or "", "link_created": bool(req.buyer_token_hash), "response": req.buyer_response,
            "response_label": ps.BUYER_RESPONSES.get(req.buyer_response, ""), "responder": req.buyer_responder_name,
            "note": req.buyer_response_note, "responded_at": req.buyer_responded_at}


async def _upload(upload: UploadFile) -> bytes:
    limit = settings.max_upload_mb * 1024 * 1024
    data = await upload.read(limit + 1)  # never read more than the limit into memory
    if len(data) > limit:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"The file is larger than {settings.max_upload_mb} MB")
    return data


def _download(att: Attachment) -> Response:
    return Response(
        files.read(att), media_type="application/octet-stream",  # always a download, never rendered in the browser
        headers={"Content-Disposition": f'attachment; filename="{att.filename}"', "X-Content-Type-Options": "nosniff"},
    )


@router.post("/procurement-events/{event_id}/attachments")
async def add_event_attachment(event_id: uuid.UUID, file: UploadFile = File(...), p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    event = await _event(db, event_id, p)
    if event.status not in ps.EDITABLE:
        raise HTTPException(status.HTTP_409_CONFLICT, "Files can only be added before the request is issued")
    try:
        await files.store(db, organization_id=p.organization_id, owner_type="procurement_event", owner_id=event.id,
                          filename=file.filename or "file", data=await _upload(file), user_id=p.user_id)
    except files.AttachmentError as exc:
        raise HTTPException(422, str(exc))
    await ps.void_buyer_approval(db, event, p.user_id, "a file was added")
    return await _detail(db, event)


@router.delete("/procurement-events/{event_id}/attachments/{attachment_id}")
async def remove_event_attachment(event_id: uuid.UUID, attachment_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    event = await _event(db, event_id, p)
    if event.status not in ps.EDITABLE:
        raise HTTPException(status.HTTP_409_CONFLICT, "Files can only be removed before the request is issued")
    att = (
        await db.execute(select(Attachment).where(Attachment.id == attachment_id, Attachment.owner_type == "procurement_event", Attachment.owner_id == event.id))
    ).scalar_one_or_none()
    if att is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    await files.remove(db, att)
    await ps.void_buyer_approval(db, event, p.user_id, "a file was removed")
    return await _detail(db, event)


@router.get("/attachments/{attachment_id}")
async def download_attachment(attachment_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> Response:
    att = (
        await db.execute(select(Attachment).where(Attachment.id == attachment_id, Attachment.organization_id == p.organization_id))
    ).scalar_one_or_none()
    if att is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if att.owner_type == "bid":
        # A bid's documents are sealed until bidding has closed, like its price.
        status_ = (
            await db.execute(
                select(ProcurementEvent.status).join(Bid, Bid.procurement_event_id == ProcurementEvent.id).where(Bid.id == att.owner_id)
            )
        ).scalar_one_or_none()
        if status_ != "closed":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Bid documents are sealed until bidding has closed")
    return _download(att)


@router.get("/procurement-events")
async def list_events(p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[dict]:
    rows = (
        await db.execute(
            select(ProcurementEvent, Opportunity.stage)
            .join(Opportunity, Opportunity.id == ProcurementEvent.opportunity_id)
            .where(ProcurementEvent.organization_id == p.organization_id)
            .order_by(ProcurementEvent.created_at.desc())
        )
    ).all()
    counts = dict(
        (await db.execute(
            select(Bid.procurement_event_id, func.count()).group_by(Bid.procurement_event_id)
        )).all()
    )
    return [
        {"id": e.id, "opportunity_id": e.opportunity_id, "title": e.title, "status": e.status,
         "submission_deadline": e.submission_deadline, "opportunity_stage": stage, "bids_received": counts.get(e.id, 0)}
        for e, stage in rows
    ]


@router.get("/opportunities/{opp_id}/procurement-event")
async def event_for_opportunity(opp_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> dict | None:
    event = (
        await db.execute(
            select(ProcurementEvent).where(ProcurementEvent.opportunity_id == opp_id, ProcurementEvent.organization_id == p.organization_id)
        )
    ).scalar_one_or_none()
    return await _detail(db, event) if event else None


@router.get("/procurement-events/{event_id}")
async def get_event(event_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> dict:
    return await _detail(db, await _event(db, event_id, p))


@router.patch("/procurement-events/{event_id}")
async def edit_event(event_id: uuid.UUID, body: EventEdit, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    event = await _event(db, event_id, p)
    try:
        await ps.edit_event(db, event, body.model_dump(exclude_unset=True), p.user_id)
    except ps.ProcurementError as exc:
        raise _fail(exc)
    return await _detail(db, event)


async def _do(db: AsyncSession, event_id: uuid.UUID, p: Principal, fn) -> dict:
    event = await _event(db, event_id, p)
    try:
        extra = await fn(event)
    except ps.ProcurementError as exc:
        raise _fail(exc)
    return {**(await _detail(db, event)), **(extra or {})}


@router.post("/procurement-events/{event_id}/buyer-link")
async def buyer_link(event_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    """Returns the buyer's sign-off token once. Any earlier link stops working."""
    async def fn(event):
        return {"buyer_token": await ps.buyer_link(db, event, p.user_id)}
    return await _do(db, event_id, p, fn)


@router.post("/procurement-events/{event_id}/invitations")
async def invite(event_id: uuid.UUID, body: InviteRequest, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    async def fn(event):
        await ps.invite(db, event, body.company_ids, p.user_id)
    return await _do(db, event_id, p, fn)


@router.post("/procurement-events/{event_id}/issue", status_code=202)
async def propose_issue(event_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    async def fn(event):
        return {"approval_request_id": str(await ps.propose_issue(db, event, p.user_id))}
    return await _do(db, event_id, p, fn)


@router.post("/procurement-events/{event_id}/invitations/{invitation_id}/link")
async def supplier_link(event_id: uuid.UUID, invitation_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    """Returns one supplier's bid token once. Any earlier link for that supplier stops working."""
    async def fn(event):
        return {"supplier_token": await ps.invitation_link(db, event, invitation_id, p.user_id)}
    return await _do(db, event_id, p, fn)


@router.post("/procurement-events/{event_id}/questions/{question_id}/answer")
async def answer_question(event_id: uuid.UUID, question_id: uuid.UUID, body: AnswerRequest, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    async def fn(event):
        await ps.answer(db, event, question_id, body.answer, body.publish, p.user_id)
    return await _do(db, event_id, p, fn)


@router.post("/procurement-events/{event_id}/close")
async def close_bidding(event_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    async def fn(event):
        return {"bids_received": await ps.close(db, event, p.user_id)}
    return await _do(db, event_id, p, fn)


@router.post("/procurement-events/{event_id}/evaluate", status_code=202)
async def evaluate(event_id: uuid.UUID, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    event = await _event(db, event_id, p)
    if event.status != "closed":
        raise HTTPException(status.HTTP_409_CONFLICT, "Bids are sealed until the request is closed")
    run, _ = await orchestrator.enqueue(db, organization_id=p.organization_id, agent="bid_evaluation",
                                        inputs={"procurement_event_id": str(event.id)}, actor_user_id=p.user_id)
    return {"agent_run_id": str(run.id)}


@router.post("/procurement-events/{event_id}/award", status_code=202)
async def record_award(event_id: uuid.UUID, body: AwardRequest, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    async def fn(event):
        rid = await ps.propose_award(db, event, bid_id=body.bid_id, decided_by=body.decided_by, note=body.note, user_id=p.user_id)
        return {"approval_request_id": str(rid)}
    return await _do(db, event_id, p, fn)


@router.put("/opportunities/{opp_id}/fee-agreement")
async def fee_agreement(opp_id: uuid.UUID, body: FeeAgreement, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    opp = await _opp(db, opp_id, p)
    try:
        rev = await ps.set_fee_agreement(db, opp, fee_model=body.fee_model, pct=body.agreed_pct, fee=body.agreed_fee, note=body.note, user_id=p.user_id)
    except ps.ProcurementError as exc:
        raise _fail(exc)
    return {"state": rev.state}


@router.post("/opportunities/{opp_id}/fee/{step}")
async def fee_step(opp_id: uuid.UUID, step: Literal["earned", "invoiced", "collected"], body: FeeStep, p: Principal = Depends(require_writer), db: AsyncSession = Depends(get_db)) -> dict:
    opp = await _opp(db, opp_id, p)
    try:
        rev = await ps.advance_fee(db, opp, step, body.reference, p.user_id)
    except ps.ProcurementError as exc:
        raise _fail(exc)
    return {"state": rev.state, "earned_amount": rev.earned_amount}


@router.get("/revenue")
async def revenue(p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> dict:
    """Earned, invoiced and collected are three separate totals; a fee counts in each stage it has reached."""
    from insani_api.models import RevenueRecord

    rows = (
        await db.execute(
            select(RevenueRecord, Transaction, Opportunity)
            .join(Transaction, Transaction.id == RevenueRecord.transaction_id)
            .join(Opportunity, Opportunity.id == Transaction.opportunity_id)
            .where(Opportunity.organization_id == p.organization_id)
            .order_by(RevenueRecord.created_at.desc())
        )
    ).all()
    zero = Decimal("0.00")
    total = lambda pred: sum(((r.earned_amount or zero) for r, _, _ in rows if pred(r)), zero)  # noqa: E731
    return {
        "awarded_value": sum(((t.awarded_value or zero) for _, t, _ in rows), zero),
        "agreed_not_yet_earned": sum((ps.fee_amount(r, t.awarded_value) for r, t, _ in rows if r.state == "agreed"), zero),
        "earned": total(lambda r: r.earned_at is not None),
        "invoiced": total(lambda r: r.invoiced_at is not None),
        "collected": total(lambda r: r.collected_at is not None),
        "records": [
            {"opportunity_id": o.id, "title": o.title, "awarded_value": t.awarded_value, "state": r.state,
             "fee_model": r.fee_model, "agreed_pct": r.agreed_pct, "agreed_fee": r.agreed_fee,
             "fee_amount": r.earned_amount if r.earned_amount is not None else ps.fee_amount(r, t.awarded_value),
             "earned_at": r.earned_at, "invoiced_at": r.invoiced_at, "collected_at": r.collected_at}
            for r, t, o in rows
        ],
    }


# ── Public links: the token is the only credential ──────────────────
async def _rfq(db: AsyncSession, event: ProcurementEvent) -> dict:
    return {"title": event.title, "scope_summary": event.scope_summary, "requirements_text": event.requirements_text,
            "submission_deadline": event.submission_deadline, **(await ps.context(db, event)),
            "attachments": [files.describe(a) for a in await files.listing(db, "procurement_event", event.id)]}


@public.get("/confirm")
@limiter.limit("60/minute")
async def buyer_confirm_view(request: Request, token: str = Query(min_length=10, max_length=200), db: AsyncSession = Depends(get_db)) -> dict:
    """What the buyer is being asked: is this inferred need real, and may quotes be collected?"""
    try:
        req, opp = await ps.requirement_for_buyer(db, token)
    except ps.Forbidden as exc:
        raise _fail(exc)
    from insani_api.models import Development, MarketplaceCategory

    dev, cat = (
        await db.execute(
            select(Development, MarketplaceCategory)
            .where(Development.id == req.development_id, MarketplaceCategory.id == req.marketplace_category_id)
        )
    ).one()
    return {"project_name": dev.name, "project_address": dev.address or "", "category": cat.name,
            "marketplace": cat.category_type, "choices": ps.BUYER_RESPONSES, "response": req.buyer_response,
            "responder": req.buyer_responder_name}


@public.post("/confirm")
@limiter.limit("20/minute")
async def buyer_confirm(request: Request, body: BuyerAnswer, db: AsyncSession = Depends(get_db)) -> dict:
    try:
        req, opp = await ps.requirement_for_buyer(db, body.token)
        first = await ps.buyer_respond(db, req, opp, response=body.response, name=body.name, note=body.note)
    except (ps.Forbidden, ps.ProcurementError) as exc:
        raise _fail(exc)
    return {"recorded": True, "already_answered": not first, "response": req.buyer_response}


@public.get("/buyer")
@limiter.limit("60/minute")
async def buyer_view(request: Request, token: str = Query(min_length=10, max_length=200), db: AsyncSession = Depends(get_db)) -> dict:
    try:
        event = await ps.event_for_buyer(db, token)
    except ps.Forbidden as exc:
        raise _fail(exc)
    return {**(await _rfq(db, event)), "status": event.status,
            "approved_at": event.buyer_approved_at, "approved_by": event.buyer_approver_name}


@public.post("/buyer/approve")
@limiter.limit("20/minute")
async def buyer_approve(request: Request, body: BuyerDecision, db: AsyncSession = Depends(get_db)) -> dict:
    try:
        event = await ps.event_for_buyer(db, body.token)
        first = await ps.buyer_approve(db, event, body.name)
    except (ps.Forbidden, ps.ProcurementError) as exc:
        raise _fail(exc)
    return {"approved": True, "already_approved": not first, "approved_at": event.buyer_approved_at}


@public.post("/buyer/request-changes")
@limiter.limit("20/minute")
async def buyer_request_changes(request: Request, body: BuyerDecision, db: AsyncSession = Depends(get_db)) -> dict:
    if len(body.note.strip()) < 5:
        raise HTTPException(422, "Say what should change")
    try:
        await ps.buyer_request_changes(db, await ps.event_for_buyer(db, body.token), body.name, body.note)
    except (ps.Forbidden, ps.ProcurementError) as exc:
        raise _fail(exc)
    return {"changes_requested": True}


def _own(bid: Bid | None) -> dict | None:
    return None if bid is None else {"id": bid.id, "total_price": bid.total_price, "submitted_at": bid.submitted_at, **(bid.payload_json or {})}


@public.get("/bid")
@limiter.limit("60/minute")
async def supplier_view(request: Request, token: str = Query(min_length=10, max_length=200), db: AsyncSession = Depends(get_db)) -> dict:
    """What one invited supplier may see: the request, its own bid, published answers, its own questions."""
    try:
        inv, event = await ps.invitation_for(db, token)
    except ps.Forbidden as exc:
        raise _fail(exc)
    if inv.status == "invited":
        inv.status = "opened"
    questions = (
        await db.execute(
            select(Clarification).where(Clarification.procurement_event_id == event.id).order_by(Clarification.created_at)
        )
    ).scalars().all()
    company = (await db.execute(select(Company.legal_name).where(Company.id == inv.company_id))).scalar_one()
    mine = await ps.own_bid(db, inv)
    return {
        **(await _rfq(db, event)), "invited_company": company, "open": ps.is_open(event),
        "invitation_status": inv.status, "declarations": ps.DECLARATIONS, "your_bid": _own(mine),
        "your_files": [files.describe(a) for a in await files.listing(db, "bid", mine.id)] if mine else [],
        # Published answers go to everyone and never say who asked. Unpublished ones only to the asker.
        "answers": [{"question": q.question, "answer": q.answer} for q in questions if q.published],
        "your_questions": [{"question": q.question, "answer": q.answer if q.answered_at else ""}
                           for q in questions if q.invitation_id == inv.id and not q.published],
    }


@public.get("/bids/{bid_id}")
@limiter.limit("60/minute")
async def supplier_bid(request: Request, bid_id: uuid.UUID, token: str = Query(min_length=10, max_length=200), db: AsyncSession = Depends(get_db)) -> dict:
    try:
        inv, _ = await ps.invitation_for(db, token)
    except ps.Forbidden as exc:
        raise _fail(exc)
    bid = await ps.own_bid(db, inv)
    if bid is None or bid.id != bid_id:
        # Same answer whether the bid exists or not: another supplier's bid is never confirmed.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This link cannot be used for that bid")
    return _own(bid)


@public.post("/bid")
@limiter.limit("30/minute")
async def supplier_submit(request: Request, body: BidSubmission, db: AsyncSession = Depends(get_db)) -> dict:
    try:
        inv, event = await ps.invitation_for(db, body.token)
        bid = await ps.submit_bid(db, inv, event, body.model_dump(exclude={"token"}))
    except (ps.Forbidden, ps.Gone, ps.ProcurementError) as exc:
        raise _fail(exc)
    return _own(bid)


@public.post("/decline")
@limiter.limit("20/minute")
async def supplier_decline(request: Request, body: TokenBody, db: AsyncSession = Depends(get_db)) -> dict:
    try:
        inv, event = await ps.invitation_for(db, body.token)
        await ps.decline(db, inv, event)
    except (ps.Forbidden, ps.Gone, ps.ProcurementError) as exc:
        raise _fail(exc)
    return {"declined": True}


@public.post("/question")
@limiter.limit("20/minute")
async def supplier_question(request: Request, body: Question, db: AsyncSession = Depends(get_db)) -> dict:
    try:
        inv, event = await ps.invitation_for(db, body.token)
        await ps.ask(db, inv, event, body.question)
    except (ps.Forbidden, ps.Gone, ps.ProcurementError) as exc:
        raise _fail(exc)
    return {"received": True}


@public.post("/bid/attachments")
@limiter.limit("30/minute")
async def supplier_upload(request: Request, token: str = Form(min_length=10, max_length=200), file: UploadFile = File(...), db: AsyncSession = Depends(get_db)) -> dict:
    """Attach a document to your own bid. Submit the bid first; closes with the deadline."""
    try:
        inv, event = await ps.invitation_for(db, token)
        if not ps.is_open(event):
            raise ps.Gone("The closing date has passed; files can no longer be added")
        bid = await ps.own_bid(db, inv)
        if bid is None:
            raise ps.ProcurementError("Submit your bid first, then attach files to it")
        att = await files.store(db, organization_id=event.organization_id, owner_type="bid", owner_id=bid.id,
                                filename=file.filename or "file", data=await _upload(file))
    except (ps.Forbidden, ps.Gone, ps.ProcurementError) as exc:
        raise _fail(exc)
    except files.AttachmentError as exc:
        raise HTTPException(422, str(exc))
    return files.describe(att)


@public.get("/attachments/{attachment_id}")
@limiter.limit("60/minute")
async def public_download(request: Request, attachment_id: uuid.UUID, token: str = Query(min_length=10, max_length=200), db: AsyncSession = Depends(get_db)) -> Response:
    """A buyer may fetch the request's files; a supplier the request's files and its own bid's files. Nothing else."""
    allowed: set[tuple[str, uuid.UUID]] = set()
    try:
        event = await ps.event_for_buyer(db, token)
        allowed.add(("procurement_event", event.id))
    except ps.Forbidden:
        try:
            inv, event = await ps.invitation_for(db, token)
        except ps.Forbidden as exc:
            raise _fail(exc)
        allowed.add(("procurement_event", event.id))
        mine = await ps.own_bid(db, inv)
        if mine:
            allowed.add(("bid", mine.id))
    att = (await db.execute(select(Attachment).where(Attachment.id == attachment_id))).scalar_one_or_none()
    if att is None or (att.owner_type, att.owner_id) not in allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This link cannot be used for that file")
    return _download(att)
