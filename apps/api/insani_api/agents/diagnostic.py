"""Diagnostic agent — exercises the approval pipeline end to end.

It proposes a harmless internal action (`diagnostic.echo`). The run then
pauses in `blocked_awaiting_approval` until an operator approves or
rejects it. Nothing external happens either way.
"""

from __future__ import annotations

from pydantic import BaseModel

from insani_api.agents.base import Agent, AgentContext


class DiagnosticInput(BaseModel):
    message: str = "approval pipeline check"


class DiagnosticOutput(BaseModel):
    approval_request_id: str
    awaiting_approval: bool = True


class DiagnosticAgent(Agent[DiagnosticInput, DiagnosticOutput]):
    name = "diagnostic"
    input_schema = DiagnosticInput
    output_schema = DiagnosticOutput
    tools = ["propose_action"]

    async def run(self, ctx: AgentContext, inputs: DiagnosticInput) -> DiagnosticOutput:
        approval_id = await ctx.tool(
            "propose_action",
            category="diagnostic.echo",
            proposed_action={"message": inputs.message},
            supporting_evidence={"note": "Internal diagnostic. No external party is contacted."},
            affected_parties=[],
            risk_flags=[],
        )
        return DiagnosticOutput(approval_request_id=str(approval_id))
