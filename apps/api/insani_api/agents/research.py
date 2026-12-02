"""Company research agent: fills in what public award records leave out.

For each company it looks the business up on the web with Claude, then hands
the report to a tool that checks and stores it. The agent itself decides
nothing about what is true; it only paces the work against the run's budget.
"""

from __future__ import annotations

import asyncio
import time
import uuid

from pydantic import BaseModel, Field

from insani_api.agents.base import Agent, AgentContext
from insani_api.core.config import settings


class ResearchInput(BaseModel):
    # How many not-yet-researched companies to take, most public awards first.
    limit: int = Field(default=10, ge=1, le=100)
    # Research exactly these companies instead (also re-researches them).
    company_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    # Spend up to this much in this run (still limited by the server's ceiling). None = the default cap.
    max_dollars: float | None = Field(default=None, gt=0, le=1000)


class ResearchOutput(BaseModel):
    selected: int = 0
    researched: int = 0
    no_match: int = 0
    errors: int = 0
    facts_stored: int = 0
    facts_dropped: int = 0
    estimated_dollars: float = 0.0
    model: str = ""
    stopped_early: str = ""
    error_samples: list[str] = Field(default_factory=list)


class CompanyResearchAgent(Agent[ResearchInput, ResearchOutput]):
    name = "research_companies"
    input_schema = ResearchInput
    output_schema = ResearchOutput
    tools = ["companies_to_research", "look_up_company", "save_company_research"]
    max_seconds = settings.research_max_seconds_per_run
    concurrency = settings.research_concurrency
    # Leave time to finish the companies already in flight.
    wind_down_seconds = 150

    async def run(self, ctx: AgentContext, inputs: ResearchInput) -> ResearchOutput:
        out = ResearchOutput()
        started = time.monotonic()
        if inputs.max_dollars is not None:
            ctx.budget.max_dollars = min(inputs.max_dollars, settings.research_max_dollars_per_run)
        companies = await ctx.tool(
            "companies_to_research", limit=inputs.limit, company_ids=[str(i) for i in inputs.company_ids]
        )
        out.selected = len(companies)
        dearest = 0.0

        for i in range(0, len(companies), self.concurrency):
            chunk = companies[i : i + self.concurrency]
            # Stop *before* spending, never mid-company: finished work is paid for and kept.
            if ctx.budget.used_dollars + dearest * len(chunk) > ctx.budget.max_dollars:
                out.stopped_early = f"Dollar cap of ${ctx.budget.max_dollars:.2f} for one run reached"
                break
            if time.monotonic() - started > self.max_seconds - self.wind_down_seconds:
                out.stopped_early = "Time limit for one run reached"
                break
            results = await asyncio.gather(
                *(ctx.tool("look_up_company", company=c) for c in chunk), return_exceptions=True
            )
            for company, result in zip(chunk, results):
                if isinstance(result, BaseException):
                    if type(result).__name__ == "LLMNotConfigured":
                        raise result  # nothing can work without a key: fail the run with that message
                    out.errors += 1
                    if len(out.error_samples) < 5:
                        out.error_samples.append(f"{company['legal_name']}: {result}"[:300])
                    await ctx.tool("save_company_research", company_id=company["id"], error=str(result))
                    continue
                ctx.budget.used_dollars += result["dollars"]
                dearest = max(dearest, result["dollars"])
                out.model = result["model"]
                stats = await ctx.tool("save_company_research", company_id=company["id"], result=result)
                out.facts_stored += stats["stored"]
                out.facts_dropped += stats["dropped"]
                if stats["status"] == "researched":
                    out.researched += 1
                else:
                    out.no_match += 1
        out.estimated_dollars = round(ctx.budget.used_dollars, 4)
        return out
