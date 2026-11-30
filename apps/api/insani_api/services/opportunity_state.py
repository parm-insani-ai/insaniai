"""Opportunity state machine.

Deterministic transitions. The LLM never invokes a transition directly —
it emits a proposed action, an operator approves it, and application code
calls one of the `transition` functions here. Every transition writes an
`audit_log` row (done by the caller).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.models import (
    AuditLog,
    Opportunity,
    OpportunityStage,
    ProcurementEvent,
    RevenueRecord,
    RevenueState,
    Transaction,
)


# Allowed transitions. One directed edge per logical advance. Terminal
# states (lost, cancelled, etc.) can be reached from any non-terminal.
_ALLOWED: dict[str, set[str]] = {
    OpportunityStage.DISCOVERED.value: {
        OpportunityStage.RESEARCHED.value,
    },
    OpportunityStage.RESEARCHED.value: {
        OpportunityStage.MATCHED.value,
    },
    OpportunityStage.MATCHED.value: {
        OpportunityStage.PENDING_VERIFICATION.value,
    },
    OpportunityStage.PENDING_VERIFICATION.value: {
        OpportunityStage.BUYER_CONTACTED.value,
        OpportunityStage.SUPPLIER_INTEREST_CONFIRMED.value,
    },
    OpportunityStage.BUYER_CONTACTED.value: {
        OpportunityStage.DEMAND_VERIFIED.value,
    },
    OpportunityStage.SUPPLIER_INTEREST_CONFIRMED.value: {
        OpportunityStage.DEMAND_VERIFIED.value,
    },
    OpportunityStage.DEMAND_VERIFIED.value: {
        OpportunityStage.BUYER_AUTHORIZATION_OBTAINED.value,
    },
    OpportunityStage.BUYER_AUTHORIZATION_OBTAINED.value: {
        OpportunityStage.PROCUREMENT_PREPARATION.value,
    },
    OpportunityStage.PROCUREMENT_PREPARATION.value: {
        OpportunityStage.TENDER_ISSUED.value,
    },
    OpportunityStage.TENDER_ISSUED.value: {
        OpportunityStage.BIDS_RECEIVED.value,
    },
    OpportunityStage.BIDS_RECEIVED.value: {
        OpportunityStage.EVALUATION_COMPLETED.value,
    },
    OpportunityStage.EVALUATION_COMPLETED.value: {
        OpportunityStage.AWARD_PENDING.value,
    },
    OpportunityStage.AWARD_PENDING.value: {
        OpportunityStage.CONTRACT_AWARDED.value,
    },
    OpportunityStage.CONTRACT_AWARDED.value: {
        OpportunityStage.FEE_EARNED.value,
    },
    OpportunityStage.FEE_EARNED.value: {
        OpportunityStage.FEE_INVOICED.value,
    },
    OpportunityStage.FEE_INVOICED.value: {
        OpportunityStage.REVENUE_COLLECTED.value,
    },
    # Terminal states have no outgoing edges here.
    OpportunityStage.REVENUE_COLLECTED.value: set(),
    OpportunityStage.ON_HOLD.value: set(),
    OpportunityStage.DISQUALIFIED.value: set(),
    OpportunityStage.LOST.value: set(),
    OpportunityStage.CANCELLED.value: set(),
    OpportunityStage.EXPIRED.value: set(),
}

_TERMINAL_INACTIVE = {
    OpportunityStage.ON_HOLD.value,
    OpportunityStage.DISQUALIFIED.value,
    OpportunityStage.LOST.value,
    OpportunityStage.CANCELLED.value,
    OpportunityStage.EXPIRED.value,
}


@dataclass
class TransitionResult:
    opportunity: Opportunity
    from_stage: str
    to_stage: str


class InvalidTransition(Exception):
    pass


class PrerequisiteNotMet(Exception):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _can_transition(frm: str, to: str) -> bool:
    if to in _TERMINAL_INACTIVE:
        return frm not in _TERMINAL_INACTIVE  # can inactivate from any live stage
    return to in _ALLOWED.get(frm, set())


def next_stages(stage: str) -> set[str]:
    """Stages an opportunity in `stage` may move to (prerequisites are checked on the move)."""
    return {s.value for s in OpportunityStage if s.value != stage and _can_transition(stage, s.value)}


async def transition(
    db: AsyncSession,
    opportunity: Opportunity,
    to_stage: str,
    *,
    actor_user_id=None,
    note: str = "",
) -> TransitionResult:
    """Attempt to advance an opportunity. Enforces prerequisites.

    Caller is responsible for commit (session-level) and for creating
    any downstream rows (ProcurementEvent, Transaction, etc.) under the
    same transaction.
    """
    frm = opportunity.stage
    if frm == to_stage:
        return TransitionResult(opportunity, frm, to_stage)

    if not _can_transition(frm, to_stage):
        raise InvalidTransition(f"Cannot transition {frm} → {to_stage}")

    # Prerequisites for consequential transitions
    if to_stage == OpportunityStage.TENDER_ISSUED.value:
        event = await _get_procurement_event(db, opportunity.id)
        if not event or not event.buyer_approved_at:
            raise PrerequisiteNotMet(
                "Tender issuance requires a buyer-approved procurement event"
            )
    elif to_stage == OpportunityStage.CONTRACT_AWARDED.value:
        tx = await _get_transaction(db, opportunity.id)
        if not tx or not tx.winning_bid_id or not tx.awarded_at:
            raise PrerequisiteNotMet(
                "Award requires a recorded winning bid and award timestamp"
            )
    elif to_stage == OpportunityStage.FEE_EARNED.value:
        rev = await _get_revenue_record(db, opportunity.id)
        if not rev or rev.state not in {
            RevenueState.AGREED.value,
            RevenueState.EARNED.value,
        }:
            raise PrerequisiteNotMet(
                "fee_earned requires a signed fee agreement row in 'agreed' or later"
            )
    elif to_stage == OpportunityStage.REVENUE_COLLECTED.value:
        rev = await _get_revenue_record(db, opportunity.id)
        if not rev or not rev.collected_at:
            raise PrerequisiteNotMet(
                "revenue_collected requires a confirmed collected_at timestamp"
            )

    opportunity.stage = to_stage
    db.add(
        AuditLog(
            organization_id=opportunity.organization_id,
            actor_user_id=actor_user_id,
            action=f"opportunity.transition.{to_stage}",
            entity_type="opportunity",
            entity_id=opportunity.id,
            before_json={"stage": frm},
            after_json={"stage": to_stage},
            note=note,
        )
    )
    return TransitionResult(opportunity, frm, to_stage)


# ── Internal helpers ────────────────────────────────────────────────

async def _get_procurement_event(db: AsyncSession, opportunity_id) -> ProcurementEvent | None:
    from sqlalchemy import select
    res = await db.execute(select(ProcurementEvent).where(ProcurementEvent.opportunity_id == opportunity_id))
    return res.scalar_one_or_none()


async def _get_transaction(db: AsyncSession, opportunity_id) -> Transaction | None:
    from sqlalchemy import select
    res = await db.execute(select(Transaction).where(Transaction.opportunity_id == opportunity_id))
    return res.scalar_one_or_none()


async def _get_revenue_record(db: AsyncSession, opportunity_id) -> RevenueRecord | None:
    from sqlalchemy import select
    tx = await _get_transaction(db, opportunity_id)
    if not tx:
        return None
    res = await db.execute(select(RevenueRecord).where(RevenueRecord.transaction_id == tx.id))
    return res.scalars().first()
