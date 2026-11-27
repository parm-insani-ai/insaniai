"""Executes approved actions. The only place side effects are performed.

Each approval category maps to one handler. A category with no handler
cannot be approved. Categories marked external additionally require
EXTERNAL_ACTIONS_ENABLED=true, which is off by default.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.core.config import settings
from insani_api.models import AgentRun, AgentRunStatus, ApprovalRequest, AuditLog
from insani_api.services import approval_service

Handler = Callable[[AsyncSession, ApprovalRequest], Awaitable[dict]]


class NoHandler(Exception):
    pass


class ExternalActionsDisabled(Exception):
    pass


async def _diagnostic_echo(db: AsyncSession, req: ApprovalRequest) -> dict:
    return {"echo": req.proposed_action_json.get("message", "")}


# category -> (handler, is_external)
HANDLERS: dict[str, tuple[Handler, bool]] = {
    "diagnostic.echo": (_diagnostic_echo, False),
}


def check_executable(category: str) -> None:
    if category not in HANDLERS:
        raise NoHandler(f"No executor is registered for category '{category}'")
    if HANDLERS[category][1] and not settings.external_actions_enabled:
        raise ExternalActionsDisabled("External actions are disabled (EXTERNAL_ACTIONS_ENABLED)")


async def _linked_run(db: AsyncSession, req: ApprovalRequest) -> AgentRun | None:
    if req.target_type != "agent_run" or req.target_id is None:
        return None
    run = (await db.execute(select(AgentRun).where(AgentRun.id == req.target_id))).scalar_one_or_none()
    if run and run.status == AgentRunStatus.BLOCKED_AWAITING_APPROVAL.value:
        return run
    return None


async def execute(db: AsyncSession, req: ApprovalRequest) -> dict:
    """Run the handler for an approved request and resume any paused run."""
    approval_service.require_approved(req)
    check_executable(req.category)
    result = await HANDLERS[req.category][0](db, req)
    db.add(
        AuditLog(
            organization_id=req.organization_id,
            actor_user_id=req.approved_by_user_id,
            action="approval.executed",
            entity_type="approval_request",
            entity_id=req.id,
            after_json={"result": result},
        )
    )
    run = await _linked_run(db, req)
    if run:
        run.status = AgentRunStatus.SUCCEEDED.value
        run.outputs_json = {**run.outputs_json, "awaiting_approval": False, "result": result}
        run.completed_at = datetime.now(timezone.utc)
    return result


async def on_rejected(db: AsyncSession, req: ApprovalRequest) -> None:
    run = await _linked_run(db, req)
    if run:
        run.status = AgentRunStatus.CANCELLED.value
        run.error_message = "Proposed action rejected by operator"
        run.completed_at = datetime.now(timezone.utc)
