"""Agent 08 — Bid Evaluation. Lays the bids side by side; awards nothing."""

from __future__ import annotations

import uuid

from pydantic import BaseModel

from insani_api.agents.base import Agent, AgentContext


class EvaluationInput(BaseModel):
    procurement_event_id: uuid.UUID


class EvaluationOutput(BaseModel):
    bids: int = 0
    shortlisted: int = 0
    summary: str = ""
    reminder: str = "The award decision belongs to the buyer. Nothing has been awarded."


class BidEvaluationAgent(Agent[EvaluationInput, EvaluationOutput]):
    name = "bid_evaluation"
    input_schema = EvaluationInput
    output_schema = EvaluationOutput
    tools = ["compare_bids"]

    async def run(self, ctx: AgentContext, inputs: EvaluationInput) -> EvaluationOutput:
        return EvaluationOutput(**await ctx.tool("compare_bids", procurement_event_id=str(inputs.procurement_event_id)))
