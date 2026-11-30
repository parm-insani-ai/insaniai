"""Agents 01 and 02 — discovery.

Deterministic pipelines: fetch from a source adapter -> validate against
the agent I/O schema -> persist through a tool -> flag possible duplicates.
The sources read so far are structured, so no LLM is involved. LLM
extraction is added when an unstructured source (web pages, PDFs) is.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from insani_api.agents.base import Agent, AgentContext
from insani_api.schemas.agent_io import CompanyRecord, DevelopmentRecord


class DiscoveryInput(BaseModel):
    region: str = "hrm"
    trade: str | None = None
    # None = the source configured on the server.
    source: (
        Literal[
            "mock",
            # developments (Halifax Open Data)
            "hrm_all", "hrm_permits", "hrm_planning", "hrm_subdivisions", "hrm_land_use",
            # businesses (Nova Scotia Open Data): construction contractors; material and equipment suppliers
            "ns_tenders", "ns_supply",
        ]
        | None
    ) = None
    # Building permits: smallest declared project value (CAD) worth ingesting.
    min_value: int = Field(default=1_000_000, ge=0, le=10_000_000_000)
    # Subdivisions: smallest number of new lots worth ingesting.
    min_new_lots: int = Field(default=5, ge=1, le=10_000)
    # Planning, subdivisions and tender awards: how far back to look.
    since_years: int = Field(default=5, ge=1, le=15)


class DiscoveryOutput(BaseModel):
    fetched: int = 0
    created: int = 0
    updated: int = 0
    rejected: int = 0
    rejection_reasons: list[str] = Field(default_factory=list)
    duplicates_flagged: int = 0
    # Source records deliberately not ingested (e.g. possible private individuals).
    skipped: int = 0
    skipped_reason: str = ""
    data_source: str = ""


class DevelopmentDiscoveryAgent(Agent[DiscoveryInput, DiscoveryOutput]):
    name = "discovery_dev"
    input_schema = DiscoveryInput
    output_schema = DiscoveryOutput
    tools = ["fetch_developments", "upsert_development", "scan_duplicates"]

    async def run(self, ctx: AgentContext, inputs: DiscoveryInput) -> DiscoveryOutput:
        out = DiscoveryOutput()
        fetched = await ctx.tool(
            "fetch_developments",
            region=inputs.region,
            source=inputs.source,
            min_value=inputs.min_value,
            min_new_lots=inputs.min_new_lots,
            since_years=inputs.since_years,
        )
        raw, out.data_source = fetched["records"], fetched["source"]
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
        out.rejection_reasons = out.rejection_reasons[:20]
        out.duplicates_flagged = await ctx.tool("scan_duplicates")
        return out


class BusinessDiscoveryAgent(Agent[DiscoveryInput, DiscoveryOutput]):
    name = "discovery_biz"
    input_schema = DiscoveryInput
    output_schema = DiscoveryOutput
    tools = ["fetch_businesses", "upsert_company", "scan_duplicates"]

    async def run(self, ctx: AgentContext, inputs: DiscoveryInput) -> DiscoveryOutput:
        out = DiscoveryOutput()
        fetched = await ctx.tool(
            "fetch_businesses", trade=inputs.trade, source=inputs.source, since_years=inputs.since_years
        )
        raw, out.data_source = fetched["records"], fetched["source"]
        out.skipped, out.skipped_reason = fetched.get("skipped", 0), fetched.get("skipped_reason", "")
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
        out.rejection_reasons = out.rejection_reasons[:20]
        out.duplicates_flagged = await ctx.tool("scan_duplicates")
        return out
