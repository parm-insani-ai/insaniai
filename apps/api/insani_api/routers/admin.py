"""Operational status, alerts and the audit trail."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core import ops_metrics
from insani_api.core.db import get_db
from insani_api.core.security import Principal, current_principal, require_admin
from insani_api.models import AgentRun, ApprovalRequest, AuditLog, Organization, User

router = APIRouter(prefix="/v1", tags=["Operations"])

# Thresholds from docs/TESTING.md (Phase 8).
FAILED_RUN_RATE = 0.05
APPROVAL_AGE_HOURS = 24
PUBLIC_5XX_RATE = 0.01
MIN_SAMPLE = 20  # do not alarm on one failure out of three
WORKER_STALL_MINUTES = 10


@router.get("/ops/status")
async def ops_status(p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> dict:
    """Health numbers for this organization and any alert they trip."""
    now = datetime.now(timezone.utc)
    day = now - timedelta(hours=24)
    finished = dict(
        (await db.execute(
            select(AgentRun.status, func.count())
            .where(AgentRun.organization_id == p.organization_id, AgentRun.created_at >= day,
                   AgentRun.status.in_(("succeeded", "failed", "budget_exceeded")))
            .group_by(AgentRun.status)
        )).all()
    )
    total = sum(finished.values())
    failed = finished.get("failed", 0) + finished.get("budget_exceeded", 0)
    oldest_queued = (
        await db.execute(
            select(func.min(AgentRun.created_at)).where(
                AgentRun.organization_id == p.organization_id, AgentRun.status == "queued")
        )
    ).scalar_one()
    oldest_approval = (
        await db.execute(
            select(func.min(ApprovalRequest.created_at)).where(
                ApprovalRequest.organization_id == p.organization_id, ApprovalRequest.status == "pending")
        )
    ).scalar_one()
    public_requests, public_rate = ops_metrics.public_error_rate()
    queued_minutes = (now - oldest_queued).total_seconds() / 60 if oldest_queued else 0.0
    approval_hours = (now - oldest_approval).total_seconds() / 3600 if oldest_approval else 0.0
    failed_rate = failed / total if total else 0.0

    paused = (
        await db.execute(select(Organization.agents_paused).where(Organization.id == p.organization_id))
    ).scalar_one()
    alerts = []
    # While agents are paused, runs are *meant* to wait; the console already says so.
    if queued_minutes > WORKER_STALL_MINUTES and not paused:
        alerts.append({"level": "warning", "code": "worker_stalled",
                       "message": f"An agent run has waited {queued_minutes:.0f} minutes. The agent worker is probably not running."})
    if total >= MIN_SAMPLE and failed_rate > FAILED_RUN_RATE:
        alerts.append({"level": "critical", "code": "agent_failure_rate",
                       "message": f"{failed} of {total} agent runs failed in the last 24 hours ({failed_rate:.0%})."})
    if approval_hours > APPROVAL_AGE_HOURS:
        alerts.append({"level": "warning", "code": "approval_queue_age",
                       "message": f"An approval has been waiting {approval_hours:.0f} hours."})
    if public_requests >= MIN_SAMPLE and public_rate > PUBLIC_5XX_RATE:
        alerts.append({"level": "critical", "code": "public_pages_failing",
                       "message": f"{public_rate:.0%} of buyer and supplier page requests failed in the last hour."})
    return {
        "checked_at": now,
        "agent_runs_24h": total, "agent_runs_failed_24h": failed, "agent_failure_rate_24h": round(failed_rate, 4),
        "agents_paused": paused,
        "oldest_queued_run_minutes": round(queued_minutes, 1),
        "oldest_pending_approval_hours": round(approval_hours, 1),
        "public_requests_last_hour": public_requests, "public_error_rate_last_hour": round(public_rate, 4),
        "alerts": alerts,
    }


@router.get("/audit-log")
async def audit_log(
    entity_type: str | None = Query(None, max_length=64),
    entity_id: uuid.UUID | None = None,
    action: str | None = Query(None, max_length=128, description="Prefix, e.g. 'approval.'"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Who did what, newest first. Read-only; there is no way to edit or delete entries."""
    stmt = select(AuditLog, User.name).outerjoin(User, User.id == AuditLog.actor_user_id).where(
        AuditLog.organization_id == p.organization_id
    )
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if action:
        stmt = stmt.where(AuditLog.action.like(action.replace("%", "") + "%"))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset))).all()
    return {
        "total": total,
        "items": [
            {"at": a.created_at, "action": a.action, "actor": name or "system", "entity_type": a.entity_type,
             "entity_id": a.entity_id, "before": a.before_json, "after": a.after_json, "note": a.note}
            for a, name in rows
        ],
    }
