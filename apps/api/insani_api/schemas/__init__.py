"""Pydantic schemas — API I/O + agent I/O.

Agent schemas enforce:
- No hallucinated facts (every factual field requires a source URL)
- Explicit tier-tagging (verified / reported / inferred / estimated)
- Nullable fields rather than fabricated defaults
"""

from insani_api.schemas.agent_io import (
    CompanyRecord,
    DevelopmentRecord,
    MarketBriefing,
    OpportunityMatchRecord,
    ProcurementRequirementRecord,
    SourceRef,
)

__all__ = [
    "CompanyRecord",
    "DevelopmentRecord",
    "MarketBriefing",
    "OpportunityMatchRecord",
    "ProcurementRequirementRecord",
    "SourceRef",
]
