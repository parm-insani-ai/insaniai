"""Structured I/O schemas for the nine agents.

These schemas are the contract between the LLM and the rest of the
system. Every factual field is:

- explicitly typed
- either required-with-source or optional-and-null
- tier-tagged where provenance matters

The orchestrator validates every agent output against these schemas
before persisting anything.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

ConfidenceTierLiteral = Literal[
    "verified", "reported", "inferred", "estimated", "confirmed"
]


class SourceRef(BaseModel):
    url: Optional[str] = None
    publisher: Optional[str] = None
    retrieved_at: Optional[datetime] = None
    snippet: Optional[str] = Field(
        default=None,
        description="Short excerpt proving the claim. Max 500 chars.",
        max_length=500,
    )

    @field_validator("url", "publisher")
    @classmethod
    def _not_blank(cls, v: Optional[str]) -> Optional[str]:
        return v if v else None


class _EvidenceFact(BaseModel):
    """A single factual field with provenance."""

    value: Optional[str | int | float | bool | datetime] = None
    tier: ConfidenceTierLiteral = "inferred"
    sources: list[SourceRef] = Field(default_factory=list)

    @field_validator("sources")
    @classmethod
    def _tier_requires_source(cls, v: list[SourceRef], info):
        tier = info.data.get("tier")
        if tier in {"verified", "reported", "confirmed"} and not v:
            raise ValueError(f"tier={tier} requires at least one source")
        return v


# ─────────────────────────────────────────────────────────────────────
# Agent 01 — Development Discovery
# ─────────────────────────────────────────────────────────────────────

class DevelopmentRecord(BaseModel):
    """One construction development discovered by Agent 01."""

    name: str
    address: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    development_type: Optional[str] = None
    residential_units: Optional[int] = None
    square_footage: Optional[int] = None
    floors: Optional[int] = None
    estimated_project_value_low: Optional[Decimal] = None
    estimated_project_value_high: Optional[Decimal] = None
    status: Optional[str] = None
    planning_application_status: Optional[str] = None
    building_permit_status: Optional[str] = None
    construction_start_estimate: Optional[datetime] = None
    completion_estimate: Optional[datetime] = None
    confidence: ConfidenceTierLiteral = "inferred"
    sources: list[SourceRef] = Field(default_factory=list)
    # Per-field tier where it differs from the record (e.g. an applicant's
    # own cost estimate inside an otherwise authoritative permit record).
    field_confidence: dict[str, ConfidenceTierLiteral] = Field(default_factory=dict)
    dedupe_key: str = ""

    @field_validator("sources")
    @classmethod
    def _require_sources(cls, v, info):
        if info.data.get("confidence") in {"verified", "reported"} and not v:
            raise ValueError(
                "verified/reported developments require at least one source"
            )
        return v


# ─────────────────────────────────────────────────────────────────────
# Agent 02 — Business Discovery
# ─────────────────────────────────────────────────────────────────────

class CompanyRecord(BaseModel):
    legal_name: str
    operating_name: Optional[str] = None
    trades: list[str] = Field(default_factory=list)
    # Material and equipment category slugs the company supplies or rents.
    materials: list[str] = Field(default_factory=list)
    equipment: list[str] = Field(default_factory=list)
    website: Optional[str] = None
    city: Optional[str] = None
    province: Optional[str] = None
    country: Optional[str] = "Canada"
    public_email: Optional[str] = None
    public_phone: Optional[str] = None
    confidence: ConfidenceTierLiteral = "inferred"
    sources: list[SourceRef] = Field(default_factory=list)
    field_confidence: dict[str, ConfidenceTierLiteral] = Field(default_factory=dict)
    # Sourced facts with no column of their own (e.g. public award counts).
    # Stored as evidence rows at `extra_confidence`.
    extra_facts: dict[str, Optional[str | int | float]] = Field(default_factory=dict)
    extra_confidence: ConfidenceTierLiteral = "reported"

    @field_validator("sources")
    @classmethod
    def _require_sources(cls, v, info):
        if info.data.get("confidence") in {"verified", "reported"} and not v:
            raise ValueError(
                "verified/reported companies require at least one source"
            )
        return v


# ─────────────────────────────────────────────────────────────────────
# Agent 03 — Market Intelligence
# ─────────────────────────────────────────────────────────────────────

class ProcurementRequirementRecord(BaseModel):
    development_name: str
    category_slug: str
    requirement_tier: ConfidenceTierLiteral = "inferred"
    title: str
    description: Optional[str] = None
    estimated_value_low: Optional[Decimal] = None
    estimated_value_high: Optional[Decimal] = None
    estimated_timing_start: Optional[datetime] = None
    estimated_timing_end: Optional[datetime] = None
    signals: list[str] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)


# ─────────────────────────────────────────────────────────────────────
# Agent 04 — Opportunity Matching
# ─────────────────────────────────────────────────────────────────────

class OpportunityMatchRecord(BaseModel):
    company_legal_name: str
    score: float = Field(..., ge=0.0, le=1.0)
    evidence_completeness: float = Field(..., ge=0.0, le=1.0)
    explanation: str
    missing_qualifications: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)
    recommended_next_action: Optional[str] = None


# ─────────────────────────────────────────────────────────────────────
# Agent 09 — Marketplace Monitoring
# ─────────────────────────────────────────────────────────────────────

class MarketBriefing(BaseModel):
    generated_at: datetime
    stale_records: int = 0
    new_signals: int = 0
    follow_ups_due: int = 0
    coverage_gaps: list[str] = Field(default_factory=list)
    overdue_bids: int = 0
    duplicates_suspected: int = 0
    narrative: str = ""
