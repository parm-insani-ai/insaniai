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

from insani_api.adapters.communication import smtp_email
from insani_api.core.config import settings
from insani_api.models import (
    AgentRun,
    AgentRunStatus,
    ApprovalRequest,
    AuditLog,
    Communication,
    ProcurementEvent,
)
from insani_api.services import approval_service, outreach_service, procurement_service

Handler = Callable[[AsyncSession, ApprovalRequest], Awaitable[dict]]


class NoHandler(Exception):
    pass


class ExternalActionsDisabled(Exception):
    pass


class ActionRefused(Exception):
    """The action can no longer be carried out (e.g. consent was withdrawn)."""


async def _diagnostic_echo(db: AsyncSession, req: ApprovalRequest) -> dict:
    return {"echo": req.proposed_action_json.get("message", "")}


# Email providers, by EMAIL_PROVIDER name. A provider is used only when it is
# selected *and* EXTERNAL_ACTIONS_ENABLED is true; otherwise approving a message
# only marks it approved, and an operator sends it by hand.
EMAIL_PROVIDERS: dict[str, Callable[[dict], Awaitable[dict]]] = {"smtp": smtp_email.send}


async def _communication_send(db: AsyncSession, req: ApprovalRequest) -> dict:
    comm = (
        await db.execute(
            select(Communication).where(
                Communication.id == req.target_id, Communication.organization_id == req.organization_id
            )
        )
    ).scalar_one_or_none()
    if comm is None or comm.status != "pending_approval":
        raise ActionRefused("This message is no longer awaiting approval")
    try:
        return await outreach_service.on_approved(db, comm, EMAIL_PROVIDERS)
    except outreach_service.OutreachRefused as exc:
        raise ActionRefused(str(exc)) from exc


async def _event(db: AsyncSession, req: ApprovalRequest) -> ProcurementEvent:
    event = (
        await db.execute(
            select(ProcurementEvent)
            .where(ProcurementEvent.id == req.target_id, ProcurementEvent.organization_id == req.organization_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if event is None:
        raise ActionRefused("The request for quotes no longer exists")
    return event


async def _issue_rfq(db: AsyncSession, req: ApprovalRequest) -> dict:
    try:
        return await procurement_service.issue(db, await _event(db, req))
    except procurement_service.ProcurementError as exc:
        raise ActionRefused(str(exc)) from exc


async def _record_award(db: AsyncSession, req: ApprovalRequest) -> dict:
    try:
        return await procurement_service.record_award(db, await _event(db, req), req.proposed_action_json)
    except procurement_service.ProcurementError as exc:
        raise ActionRefused(str(exc)) from exc


# category -> (handler, is_external)
HANDLERS: dict[str, tuple[Handler, bool]] = {
    "diagnostic.echo": (_diagnostic_echo, False),
    # Not flagged external here because approving does not by itself send anything;
    # the handler only dispatches when a provider exists and external actions are on.
    outreach_service.CATEGORY: (_communication_send, False),
    # Issuing makes supplier links usable; the links are delivered by the operator.
    procurement_service.ISSUE_CATEGORY: (_issue_rfq, False),
    procurement_service.AWARD_CATEGORY: (_record_award, False),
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
    if req.category == procurement_service.AWARD_CATEGORY and req.target_id:
        await procurement_service.withdraw_award(db, await _event(db, req))
    if req.target_type == "communication" and req.target_id:
        comm = (await db.execute(select(Communication).where(Communication.id == req.target_id))).scalar_one_or_none()
        if comm and comm.status == "pending_approval":
            comm.status = "rejected"  # never sent
    run = await _linked_run(db, req)
    if run:
        run.status = AgentRunStatus.CANCELLED.value
        run.error_message = "Proposed action rejected by operator"
        run.completed_at = datetime.now(timezone.utc)
