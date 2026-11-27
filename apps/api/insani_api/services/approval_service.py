"""Approval framework — single choke point for consequential external actions."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core.config import settings
from insani_api.models import ApprovalRequest, ApprovalStatus, AuditLog


class ApprovalExpired(Exception):
    pass


class ApprovalAlreadyResolved(Exception):
    pass


@dataclass
class ProposeArgs:
    category: str
    proposed_action: dict
    supporting_evidence: dict
    affected_parties: list[dict]
    risk_flags: list[str]
    target_type: str = ""
    target_id: uuid.UUID | None = None
    organization_id: uuid.UUID | None = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def propose(db: AsyncSession, args: ProposeArgs) -> ApprovalRequest:
    """Register a pending approval. Side effect executes only after approve()."""
    req = ApprovalRequest(
        organization_id=args.organization_id,
        category=args.category,
        proposed_action_json=args.proposed_action,
        supporting_evidence_json=args.supporting_evidence,
        affected_parties_json=args.affected_parties,
        risk_flags_json=args.risk_flags,
        status=ApprovalStatus.PENDING.value,
        expires_at=_utcnow() + timedelta(hours=settings.approval_expiry_hours),
        target_type=args.target_type,
        target_id=args.target_id,
    )
    db.add(req)
    await db.flush()  # assigns req.id for the audit row
    db.add(
        AuditLog(
            organization_id=args.organization_id,
            action="approval.proposed",
            entity_type="approval_request",
            entity_id=req.id,
            after_json={"category": args.category, "target_type": args.target_type},
        )
    )
    return req


async def approve(
    db: AsyncSession,
    approval_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    note: str = "",
) -> ApprovalRequest:
    req = await _get(db, approval_id)
    _check_pending(req)
    req.status = ApprovalStatus.APPROVED.value
    req.approved_by_user_id = user_id
    req.approved_at = _utcnow()
    req.operator_note = note
    db.add(
        AuditLog(
            organization_id=req.organization_id,
            actor_user_id=user_id,
            action="approval.approved",
            entity_type="approval_request",
            entity_id=req.id,
            note=note,
        )
    )
    return req


async def reject(
    db: AsyncSession,
    approval_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    note: str = "",
) -> ApprovalRequest:
    req = await _get(db, approval_id)
    _check_pending(req)
    req.status = ApprovalStatus.REJECTED.value
    req.approved_by_user_id = user_id
    req.approved_at = _utcnow()
    req.operator_note = note
    db.add(
        AuditLog(
            organization_id=req.organization_id,
            actor_user_id=user_id,
            action="approval.rejected",
            entity_type="approval_request",
            entity_id=req.id,
            note=note,
        )
    )
    return req


async def _get(db: AsyncSession, approval_id: uuid.UUID) -> ApprovalRequest:
    res = await db.execute(select(ApprovalRequest).where(ApprovalRequest.id == approval_id))
    req = res.scalar_one_or_none()
    if not req:
        raise LookupError(f"Approval {approval_id} not found")
    return req


def _check_pending(req: ApprovalRequest) -> None:
    if req.status != ApprovalStatus.PENDING.value:
        raise ApprovalAlreadyResolved(f"Approval already {req.status}")
    if req.expires_at and req.expires_at < _utcnow():
        req.status = ApprovalStatus.EXPIRED.value
        raise ApprovalExpired("Approval window expired")


def require_approved(req: ApprovalRequest) -> None:
    """Gate function for services that execute an approved action."""
    if req.status != ApprovalStatus.APPROVED.value:
        raise ApprovalAlreadyResolved(
            f"Cannot execute: approval is {req.status}"
        )
