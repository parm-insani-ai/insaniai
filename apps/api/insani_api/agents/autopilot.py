"""Agent 09 — Autopilot. Does the routine work so the operator only makes decisions.

Runs the other agents in order and reports what changed and what now needs a
person. It never contacts anyone and never approves anything: every draft it
causes still lands in Approvals. A failing step is reported and the rest
continue.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from insani_api.agents.base import Agent, AgentContext


class AutopilotInput(BaseModel):
    # None = use the organization's saved settings.
    research_dollars: float | None = Field(default=None, ge=0, le=1000)
    min_project_value: int | None = Field(default=None, ge=0, le=10_000_000_000)


class AutopilotOutput(BaseModel):
    new_projects: int = 0
    new_companies: int = 0
    duplicates_merged: int = 0
    opportunities_created: int = 0
    opportunities_ranked: int = 0
    companies_researched: int = 0
    research_dollars: float = 0.0
    steps_failed: dict[str, str] = Field(default_factory=dict)
    actions_waiting: int = 0
    top_actions: list[str] = Field(default_factory=list)
    reminder: str = "Nobody was contacted. Anything outbound is waiting in Approvals."


class AutopilotAgent(Agent[AutopilotInput, AutopilotOutput]):
    name = "autopilot"
    input_schema = AutopilotInput
    output_schema = AutopilotOutput
    tools = ["autopilot_settings", "run_step", "merge_exact_duplicates", "next_actions"]
    max_seconds = 1500

    async def run(self, ctx: AgentContext, inputs: AutopilotInput) -> AutopilotOutput:
        out = AutopilotOutput()
        cfg = await ctx.tool("autopilot_settings")
        budget = cfg["research_dollars_per_day"] if inputs.research_dollars is None else inputs.research_dollars
        min_value = cfg["min_project_value"] if inputs.min_project_value is None else inputs.min_project_value

        async def step(label: str, agent: str, step_inputs: dict) -> dict:
            try:
                return await ctx.tool("run_step", agent=agent, inputs=step_inputs)
            except Exception as exc:  # one broken source must not stop the rest of the day's work
                out.steps_failed[label] = f"{type(exc).__name__}: {exc}"[:300]
                return {}

        out.new_projects = (await step("projects", "discovery_dev", {})).get("created", 0)
        out.new_companies = (await step("companies", "discovery_biz", {})).get("created", 0)
        out.duplicates_merged = (await ctx.tool("merge_exact_duplicates"))["merged"]
        made = await step("opportunities", "market_intelligence", {"min_value": min_value, "min_units": 100_000})
        out.opportunities_created = made.get("opportunities_created", 0)
        # Re-rank everything open, so new companies and new answers from company pages take effect.
        out.opportunities_ranked = (await step("ranking", "opportunity_matching", {})).get("matched", 0)

        actions = await ctx.tool("next_actions")
        research = next((a for a in actions if a["kind"] == "research"), None)
        if budget > 0 and cfg["research_available"] and research:
            done = await step("research", "research_companies", {"company_ids": research["company_ids"], "max_dollars": budget})
            out.companies_researched, out.research_dollars = done.get("researched", 0), done.get("estimated_dollars", 0.0)
            actions = await ctx.tool("next_actions")
        out.actions_waiting = len(actions)
        out.top_actions = [a["title"] for a in actions[:5]]
        return out
