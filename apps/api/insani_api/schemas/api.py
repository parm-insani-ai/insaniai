"""API request/response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Generic, Literal, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ── Auth ────────────────────────────────────────────────────────────
class BootstrapRequest(BaseModel):
    organization_name: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    password: str = Field(min_length=12, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(max_length=500)


class UserOut(ORM):
    id: uuid.UUID
    organization_id: uuid.UUID
    email: str
    name: str
    role: str
    is_active: bool


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserOut


RoleLiteral = Literal["admin", "operator", "business_dev", "procurement", "read_only"]


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    password: str = Field(min_length=12, max_length=200)
    role: RoleLiteral = "operator"


# ── Core entities ───────────────────────────────────────────────────
class PasswordChange(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(min_length=12, max_length=200)


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=12, max_length=200)


class UserUpdate(BaseModel):
    role: Optional[RoleLiteral] = None
    is_active: Optional[bool] = None


class CategoryOut(ORM):
    id: uuid.UUID
    category_type: str
    slug: str
    name: str


class DevelopmentOut(ORM):
    id: uuid.UUID
    name: str
    address: str
    municipality: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    development_type: str
    residential_units: Optional[int] = None
    square_footage: Optional[int] = None
    floors: Optional[int] = None
    estimated_project_value_low: Optional[Decimal] = None
    estimated_project_value_high: Optional[Decimal] = None
    status: str
    planning_application_status: str
    building_permit_status: str
    confidence: str
    last_verified_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


DevStatusLiteral = Literal[
    "planned", "applied", "approved", "permitted", "under_construction",
    "topped_out", "substantial_completion", "closed",
]


class DevelopmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=500)
    address: str = Field(default="", max_length=500)
    development_type: str = Field(default="", max_length=100)
    residential_units: Optional[int] = Field(default=None, ge=0)
    floors: Optional[int] = Field(default=None, ge=0)
    status: DevStatusLiteral = "planned"


class DevelopmentUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=500)
    address: Optional[str] = Field(default=None, max_length=500)
    development_type: Optional[str] = Field(default=None, max_length=100)
    residential_units: Optional[int] = Field(default=None, ge=0)
    floors: Optional[int] = Field(default=None, ge=0)
    status: Optional[DevStatusLiteral] = None


class CompanyOut(ORM):
    id: uuid.UUID
    legal_name: str
    operating_name: str
    business_type: str
    website: str
    public_email: str
    public_phone: str
    city: str
    province: str
    participation_status: str
    verification_status: str
    last_verified_at: Optional[datetime] = None
    address_line1: str = ""
    postal_code: str = ""
    description_summary: str = ""
    employee_count_estimate: Optional[int] = None
    research_status: str = ""
    research_note: str = ""
    researched_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class CompanyDetail(CompanyOut):
    capabilities: list[CategoryOut] = []


CompanyStatusLiteral = Literal[
    "discovered", "researched", "contacted", "interested", "qualified",
    "active_participant", "inactive", "do_not_contact",
]


class CompanyCreate(BaseModel):
    legal_name: str = Field(min_length=1, max_length=500)
    operating_name: str = Field(default="", max_length=500)
    website: str = Field(default="", max_length=500)
    city: str = Field(default="", max_length=100)
    province: str = Field(default="", max_length=100)


class CompanyUpdate(BaseModel):
    operating_name: Optional[str] = Field(default=None, max_length=500)
    website: Optional[str] = Field(default=None, max_length=500)
    city: Optional[str] = Field(default=None, max_length=100)
    province: Optional[str] = Field(default=None, max_length=100)
    participation_status: Optional[CompanyStatusLiteral] = None


class CompanyImportRow(BaseModel):
    legal_name: str = Field(min_length=1, max_length=500)
    operating_name: Optional[str] = Field(default=None, max_length=500)
    trades: list[str] = Field(default_factory=list, max_length=30)
    website: Optional[str] = Field(default=None, max_length=500)
    city: Optional[str] = Field(default=None, max_length=100)
    province: Optional[str] = Field(default=None, max_length=100)
    public_email: Optional[str] = Field(default=None, max_length=255)
    public_phone: Optional[str] = Field(default=None, max_length=50)


class CompanyImport(BaseModel):
    # Where the list came from. Without it the rows are stored as `inferred`.
    source_url: Optional[str] = Field(default=None, max_length=1000, pattern=r"^https?://\S+$")
    publisher: str = Field(default="", max_length=255)
    rows: list[CompanyImportRow] = Field(min_length=1, max_length=2000)


class ImportResult(BaseModel):
    created: int
    updated: int
    confidence: str
    unknown_trades: list[str]
    duplicates_flagged: int


class DuplicateSide(BaseModel):
    id: uuid.UUID
    name: str
    detail: str
    confidence: str
    evidence_count: int
    created_at: datetime


class DuplicateOut(BaseModel):
    id: uuid.UUID
    entity_type: str
    score: Decimal
    reason: str
    status: str
    a: DuplicateSide
    b: DuplicateSide


class MergeRequest(BaseModel):
    keep: uuid.UUID


class EvidenceOut(BaseModel):
    field_name: str
    extracted_value: str
    confidence: str
    source_url: str
    publisher: str
    extracted_at: datetime


class OpportunityOut(ORM):
    id: uuid.UUID
    requirement_id: uuid.UUID
    title: str
    stage: str
    confidence: str
    recommended_next_action: str
    monetization_model: str
    assigned_user_id: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime


class OpportunityRow(OpportunityOut):
    development_id: uuid.UUID
    development_name: str
    trade_slug: str
    trade_name: str
    # trade (subcontracting) | material | equipment
    marketplace: str = "trade"
    requirement_tier: str
    estimated_value_low: Optional[Decimal] = None
    estimated_value_high: Optional[Decimal] = None
    match_count: int = 0
    top_match_name: Optional[str] = None
    top_match_score: Optional[Decimal] = None


class MatchOut(BaseModel):
    company_id: uuid.UUID
    company_name: str
    city: str
    research_status: str
    score: Decimal
    evidence_completeness: Decimal
    explanation: str
    features: dict[str, Optional[float]]
    missing: list[str]
    risk_flags: list[str]
    recommended_next_action: str


class OpportunityDetail(OpportunityRow):
    requirement_description: str
    development_address: str
    development_status: str
    matches: list[MatchOut]
    # The weights and factor labels the scores were computed with.
    weights: dict[str, float]
    factor_labels: dict[str, str]
    allowed_next_stages: list[str]


class TradeMarket(BaseModel):
    marketplace: str = "trade"
    trade_slug: str
    trade_name: str
    opportunities: int
    estimated_value_low: Decimal
    estimated_value_high: Decimal
    companies: int
    companies_researched: int


class ContactOut(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID
    full_name: str
    role_title: str
    email: str
    phone: str
    source_url: str
    consent_status: str  # none | granted | suppressed
    consent_basis: str
    consent_note: str
    consent_source_url: str
    consent_expires_at: Optional[datetime] = None
    # Why this contact cannot be emailed right now; empty when it can.
    blocked_reason: str


class ContactCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=255)
    role_title: str = Field(default="", max_length=255)
    email: EmailStr
    phone: str = Field(default="", max_length=64)
    source_url: str = Field(default="", max_length=1024, pattern=r"^(https?://\S+)?$")


class ConsentRecord(BaseModel):
    basis: Literal["express", "existing_business_relationship", "conspicuous_publication"]
    source_url: str = Field(default="", max_length=1024, pattern=r"^(https?://\S+)?$")
    note: str = Field(default="", max_length=2000)
    # The operator confirms they checked the basis themselves.
    confirmed: Literal[True]


class SuppressRequest(BaseModel):
    note: str = Field(default="Suppressed by an operator", max_length=2000)


class OutreachRequest(BaseModel):
    contact_id: uuid.UUID
    purpose: Literal["supplier_interest", "buyer_verification"] = "supplier_interest"


class CommunicationOut(BaseModel):
    id: uuid.UUID
    opportunity_id: uuid.UUID
    opportunity_title: str
    company_id: Optional[uuid.UUID] = None
    company_name: str
    contact_id: Optional[uuid.UUID] = None
    to_email: str
    purpose: str
    subject: str
    body: str
    # Exactly what the recipient would receive, including the fixed disclosure and footer.
    full_text: str
    status: str
    drafted_by: str
    sent_method: str
    sent_at: Optional[datetime] = None
    approval_request_id: Optional[uuid.UUID] = None
    risk_flags: list[str]
    reply_outcome: str
    reply_note: str
    replied_at: Optional[datetime] = None
    created_at: datetime
    note: str = ""


class CommunicationEdit(BaseModel):
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=5000)


class ReplyRecord(BaseModel):
    outcome: Literal["interested", "not_interested", "unsubscribe", "other"]
    note: str = Field(default="", max_length=5000)


class SenderProfile(BaseModel):
    legal_name: str = Field(default="", max_length=255)
    mailing_address: str = Field(default="", max_length=500)
    reply_email: str = Field(default="", max_length=255, pattern=r"^([^@\s]+@[^@\s]+\.[^@\s]+)?$")
    phone: str = Field(default="", max_length=64)


class SenderProfileOut(SenderProfile):
    complete: bool
    email_provider: str
    external_actions_enabled: bool
    unsubscribe_link_public: bool
    consent_bases: dict[str, str]


class StageCount(BaseModel):
    stage: str
    count: int


class WeightsOut(BaseModel):
    weights: dict[str, float]
    defaults: dict[str, float]
    labels: dict[str, str]


class WeightsUpdate(BaseModel):
    weights: dict[str, float] = Field(max_length=12)


class MergeExactResult(BaseModel):
    merged: int
    skipped: int


class OpportunityCreate(BaseModel):
    development_id: uuid.UUID
    category_type: Literal["trade", "material", "equipment"] = "trade"
    category_slug: str = Field(max_length=100)
    title: str = Field(min_length=1, max_length=500)
    description: str = Field(default="", max_length=5000)


class TransitionRequest(BaseModel):
    to_stage: str = Field(max_length=64)
    note: str = Field(default="", max_length=2000)


# ── Agents and approvals ────────────────────────────────────────────
class AgentInfo(BaseModel):
    name: str
    description: str
    tools: list[str]
    queued: int = 0
    running: int = 0
    last_status: Optional[str] = None
    last_run_at: Optional[datetime] = None


class AgentRunCreate(BaseModel):
    agent: str = Field(max_length=64)
    inputs: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: Optional[str] = Field(default=None, max_length=255)


class AgentRunOut(ORM):
    id: uuid.UUID
    agent: str
    status: str
    attempts: int
    inputs_json: dict
    outputs_json: dict
    error_message: str
    dollar_cost: Decimal
    wall_seconds: Decimal
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class ApprovalOut(ORM):
    id: uuid.UUID
    category: str
    proposed_action_json: dict
    supporting_evidence_json: dict
    affected_parties_json: list
    risk_flags_json: list
    status: str
    expires_at: datetime
    approved_by_user_id: Optional[uuid.UUID] = None
    approved_at: Optional[datetime] = None
    operator_note: str
    target_type: str
    target_id: Optional[uuid.UUID] = None
    created_at: datetime


class ApprovalDecision(BaseModel):
    note: str = Field(default="", max_length=2000)


class OverviewOut(BaseModel):
    developments: int
    companies: int
    active_participants: int
    opportunities: int
    pending_approvals: int
    agent_runs_queued: int
    agent_runs_failed: int
    agents_paused: bool
    pending_duplicates: int
    companies_researched: int
    # Whether the server has an AI key. The key itself is never returned.
    research_configured: bool
    research_model: str
    has_mock_data: bool
    development_source: str
    business_source: str
    # Licence attribution lines that must be shown with the data.
    attributions: list[dict[str, str]]
