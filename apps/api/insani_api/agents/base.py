"""Agent base class, execution context, and tool registry.

Rules (enforced by design):
- Agents never import SQLAlchemy models or call the DB directly.
- Agents only use `ctx.tool(name)` to perform side effects or retrieve data.
- Every factual output must include at least one source URL or document key.
"""

from __future__ import annotations

import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Generic, TypeVar

from pydantic import BaseModel

from insani_api.core.logging import logger

InputT = TypeVar("InputT", bound=BaseModel)
OutputT = TypeVar("OutputT", bound=BaseModel)

ToolFn = Callable[..., Awaitable[Any]]


@dataclass
class AgentBudget:
    max_dollars: float = 2.0
    max_seconds: int = 120
    used_dollars: float = 0.0
    used_seconds: float = 0.0

    def consume(self, dollars: float = 0.0, seconds: float = 0.0) -> None:
        self.used_dollars += dollars
        self.used_seconds += seconds
        if self.used_dollars > self.max_dollars:
            raise BudgetExceeded(f"Dollar cap exceeded: {self.used_dollars} > {self.max_dollars}")
        if self.used_seconds > self.max_seconds:
            raise BudgetExceeded(f"Time cap exceeded: {self.used_seconds} > {self.max_seconds}s")


class BudgetExceeded(RuntimeError):
    pass


class EvidenceMissing(ValueError):
    pass


@dataclass
class AgentContext:
    """Everything an agent is allowed to touch, bound at run time."""

    agent_run_id: uuid.UUID
    agent_name: str
    organization_id: uuid.UUID
    budget: AgentBudget = field(default_factory=AgentBudget)
    _tools: dict[str, ToolFn] = field(default_factory=dict)

    def register(self, name: str, fn: ToolFn) -> None:
        self._tools[name] = fn

    async def tool(self, name: str, **kwargs: Any) -> Any:
        if name not in self._tools:
            raise KeyError(f"No tool '{name}' registered for agent {self.agent_name}")
        start = time.monotonic()
        try:
            result = await self._tools[name](**kwargs)
            return result
        finally:
            elapsed = time.monotonic() - start
            self.budget.consume(seconds=elapsed)

    def log(self, event: str, **kv: Any) -> None:
        logger.info(
            event,
            agent=self.agent_name,
            agent_run_id=str(self.agent_run_id),
            organization_id=str(self.organization_id),
            **kv,
        )


class Agent(ABC, Generic[InputT, OutputT]):
    """Base agent. Subclasses declare input/output schemas and implement `run`."""

    name: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]
    # Names of the only tools this agent may call. Granted by the orchestrator.
    tools: list[str] = []
    # Wall-clock limit for one run. None = the server default (MAX_AGENT_SECONDS_PER_RUN).
    max_seconds: int | None = None

    @abstractmethod
    async def run(self, ctx: AgentContext, inputs: InputT) -> OutputT: ...

    async def __call__(self, ctx: AgentContext, inputs: InputT) -> OutputT:
        ctx.log("agent.started", inputs=inputs.model_dump())
        try:
            result = await self.run(ctx, inputs)
        except Exception as exc:
            ctx.log("agent.failed", error=str(exc))
            raise
        validated = self.output_schema.model_validate(result)
        ctx.log("agent.succeeded", used_dollars=ctx.budget.used_dollars)
        return validated  # type: ignore[return-value]


# ─── Tool registry ─────────────────────────────────────────────────

class ToolRegistry:
    """Registry of permitted tool factories keyed by name.

    Each factory is a callable that receives (db, services, config) and
    returns an async tool function. The orchestrator wires an agent's
    allowed tools onto its context at run time, so an agent cannot call
    tools it was not granted.
    """

    def __init__(self) -> None:
        self._factories: dict[str, Callable[..., ToolFn]] = {}

    def register(self, name: str, factory: Callable[..., ToolFn]) -> None:
        self._factories[name] = factory

    def build(self, name: str, **deps: Any) -> ToolFn:
        if name not in self._factories:
            raise KeyError(f"Unknown tool: {name}")
        return self._factories[name](**deps)

    @property
    def names(self) -> list[str]:
        return sorted(self._factories)


registry = ToolRegistry()
