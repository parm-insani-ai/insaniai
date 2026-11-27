"""Agents 01 and 02 — Phase 1 versions.

In Phase 1 these are deterministic pipelines over the mock adapters:
fetch -> validate against the agent I/O schema -> persist through a tool.
No LLM is called yet. LLM-based extraction from live sources is Phase 2;
the contract (inputs, outputs, tools) stays the same.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, ValidationError

from insani_api.agents.base import Agent, AgentContext
from insani_api.schemas.agent_io import CompanyRecord, DevelopmentRecord


class DiscoveryInput(BaseModel):
    region: str = "hrm"
    trade: str | None = None


class DiscoveryOutput(BaseModel):
    fetched: int = 0
    created: int = 0
    updated: int = 0
    rejected: int = 0
    rejection_reasons: list[str] = Field(default_factory=list)
    data_source: str = "mock"


class DevelopmentDiscoveryAgent(Agent[DiscoveryInput, DiscoveryOutput]):
    name = "discovery_dev"
    input_schema = DiscoveryInput
    output_schema = DiscoveryOutput
    tools = ["fetch_developments", "upsert_development"]

    async def run(self, ctx: AgentContext, inputs: DiscoveryInput) -> DiscoveryOutput:
        out = DiscoveryOutput()
        raw = await ctx.tool("fetch_developments", region=inputs.region)
        out.fetched = len(raw)
        for item in raw:
            try:
                record = DevelopmentRecord.model_validate(item)
            except ValidationError as exc:
                out.rejected += 1
                out.rejection_reasons.append(f"{item.get('name', '?')}: {exc.errors()[0]['msg']}")
                continue
            created = await ctx.tool("upsert_development", record=record)
            if created:
                out.created += 1
            else:
                out.updated += 1
        return out


class BusinessDiscoveryAgent(Agent[DiscoveryInput, DiscoveryOutput]):
    name = "discovery_biz"
    input_schema = DiscoveryInput
    output_schema = DiscoveryOutput
    tools = ["fetch_businesses", "upsert_company"]

    async def run(self, ctx: AgentContext, inputs: DiscoveryInput) -> DiscoveryOutput:
        out = DiscoveryOutput()
        raw = await ctx.tool("fetch_businesses", trade=inputs.trade)
        out.fetched = len(raw)
        for item in raw:
            try:
                record = CompanyRecord.model_validate(item)
            except ValidationError as exc:
                out.rejected += 1
                out.rejection_reasons.append(
                    f"{item.get('legal_name', '?')}: {exc.errors()[0]['msg']}"
                )
                continue
            created = await ctx.tool("upsert_company", record=record)
            if created:
                out.created += 1
            else:
                out.updated += 1
        return out
