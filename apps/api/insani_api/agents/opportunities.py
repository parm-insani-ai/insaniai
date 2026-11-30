"""Agents 03/05 (market intelligence + origination) and 04 (matching).

Both are thin: the reasoning is deterministic application code behind tools.
"""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from insani_api.agents.base import Agent, AgentContext


class IntelligenceInput(BaseModel):
    # Developments at or above either threshold get trade packages inferred.
    min_value: int = Field(default=10_000_000, ge=0, le=10_000_000_000)
    min_units: int = Field(default=50, ge=1, le=100_000)
    # Or exactly these developments, whatever their size.
    development_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    # Which marketplaces to generate for: subcontract trades, material supply, equipment hire.
    marketplaces: list[Literal["trade", "material", "equipment"]] = Field(default_factory=lambda: ["trade"], min_length=1)
    # Rank companies for the new opportunities straight away.
    then_match: bool = True


class IntelligenceOutput(BaseModel):
    developments: int = 0
    skipped_unknown_type: int = 0
    skipped_implausible_value: int = 0
    requirements_created: int = 0
    opportunities_created: int = 0
    already_existed: int = 0
    matched: int = 0
    without_candidates: int = 0
    matches_stored: int = 0
    basis: str = "Deterministic rules over municipal records; every requirement is inferred, none is a tender."


class MarketIntelligenceAgent(Agent[IntelligenceInput, IntelligenceOutput]):
    name = "market_intelligence"
    input_schema = IntelligenceInput
    output_schema = IntelligenceOutput
    tools = ["generate_opportunities", "match_opportunities"]
    max_seconds = 600

    async def run(self, ctx: AgentContext, inputs: IntelligenceInput) -> IntelligenceOutput:
        made = await ctx.tool(
            "generate_opportunities", min_value=inputs.min_value, min_units=inputs.min_units,
            development_ids=[str(i) for i in inputs.development_ids], marketplaces=inputs.marketplaces,
        )
        out = IntelligenceOutput(**made)
        if inputs.then_match and (out.opportunities_created or inputs.development_ids):
            matched = await ctx.tool("match_opportunities", opportunity_ids=[])
            out.matched, out.without_candidates = matched["matched"], matched["without_candidates"]
            out.matches_stored = matched["matches_stored"]
        return out


class MatchingInput(BaseModel):
    # Empty = every opportunity not yet past the "matched" stage.
    opportunity_ids: list[uuid.UUID] = Field(default_factory=list, max_length=2000)


class MatchingOutput(BaseModel):
    opportunities: int = 0
    matched: int = 0
    without_candidates: int = 0
    matches_stored: int = 0


class OpportunityMatchingAgent(Agent[MatchingInput, MatchingOutput]):
    name = "opportunity_matching"
    input_schema = MatchingInput
    output_schema = MatchingOutput
    tools = ["match_opportunities"]
    max_seconds = 600

    async def run(self, ctx: AgentContext, inputs: MatchingInput) -> MatchingOutput:
        return MatchingOutput(
            **await ctx.tool("match_opportunities", opportunity_ids=[str(i) for i in inputs.opportunity_ids])
        )
