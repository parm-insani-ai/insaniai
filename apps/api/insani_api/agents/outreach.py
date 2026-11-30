"""Agent 06 — Business Development. Drafts; never sends.

For the top-ranked companies of one opportunity it asks a tool to draft a
message to a contact who may lawfully be emailed. Whether a contact may be
emailed is decided by the tool (consent records), not by this agent. Every
draft the tool creates is already waiting in Approvals.
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field

from insani_api.agents.base import Agent, AgentContext


class OutreachInput(BaseModel):
    opportunity_id: uuid.UUID
    top_n: int = Field(default=3, ge=1, le=10)


class OutreachOutput(BaseModel):
    companies_considered: int = 0
    drafted: int = 0
    skipped: int = 0
    # company -> why nothing was drafted for it
    skipped_reasons: dict[str, str] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    reminder: str = "Drafts are in Approvals. Nothing has been sent."


class BusinessDevelopmentAgent(Agent[OutreachInput, OutreachOutput]):
    name = "business_development"
    input_schema = OutreachInput
    output_schema = OutreachOutput
    tools = ["outreach_candidates", "draft_outreach"]
    max_seconds = 300

    async def run(self, ctx: AgentContext, inputs: OutreachInput) -> OutreachOutput:
        out = OutreachOutput()
        candidates = await ctx.tool("outreach_candidates", opportunity_id=str(inputs.opportunity_id), top_n=inputs.top_n)
        out.companies_considered = len(candidates)
        for candidate in candidates:
            name, contacts = candidate["company"], candidate["contacts"]
            usable = [c for c in contacts if not c["blocked_reason"]]
            if not usable:
                out.skipped += 1
                out.skipped_reasons[name] = contacts[0]["blocked_reason"] if contacts else "No contact on record"
                continue
            result = await ctx.tool("draft_outreach", opportunity_id=str(inputs.opportunity_id), contact_id=usable[0]["id"])
            if result["drafted"]:
                out.drafted += 1
                if result.get("note"):
                    out.notes.append(f"{name}: {result['note']}")
            else:
                out.skipped += 1
                out.skipped_reasons[name] = result["reason"]
        return out
