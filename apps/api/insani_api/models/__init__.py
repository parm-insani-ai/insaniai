"""SQLAlchemy ORM entities for Mardana.

Grouped here as one module for V1. Split per entity when it grows past
~1500 lines. Every entity mirrors `docs/DATABASE.md`.

Conventions:
- UUID primary keys (server-generated)
- created_at / updated_at timestamps (UTC, tz-aware)
- Enum values are stored as strings for migration flexibility
- Foreign keys use `ondelete="CASCADE"` only where logically owned
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Base with UUID PK + timestamps."""

    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=_utcnow,
        nullable=False,
    )


# ─────────────────────────────────────────────────────────────────────
# Enums — stored as strings
# ─────────────────────────────────────────────────────────────────────

class UserRole(str, enum.Enum):
    ADMIN = "admin"
    OPERATOR = "operator"
    BUSINESS_DEV = "business_dev"
    PROCUREMENT = "procurement"
    READ_ONLY = "read_only"


class ConfidenceTier(str, enum.Enum):
    VERIFIED = "verified"
    REPORTED = "reported"
    INFERRED = "inferred"
    ESTIMATED = "estimated"
    CONFIRMED = "confirmed"


class CompanyStatus(str, enum.Enum):
    DISCOVERED = "discovered"
    RESEARCHED = "researched"
    CONTACTED = "contacted"
    INTERESTED = "interested"
    QUALIFIED = "qualified"
    ACTIVE_PARTICIPANT = "active_participant"
    INACTIVE = "inactive"
    DO_NOT_CONTACT = "do_not_contact"


class DevelopmentStatus(str, enum.Enum):
    PLANNED = "planned"
    APPLIED = "applied"
    APPROVED = "approved"
    PERMITTED = "permitted"
    UNDER_CONSTRUCTION = "under_construction"
    TOPPED_OUT = "topped_out"
    SUBSTANTIAL_COMPLETION = "substantial_completion"
    CLOSED = "closed"


class OpportunityStage(str, enum.Enum):
    DISCOVERED = "discovered"
    RESEARCHED = "researched"
    MATCHED = "matched"
    PENDING_VERIFICATION = "pending_verification"
    BUYER_CONTACTED = "buyer_contacted"
    SUPPLIER_INTEREST_CONFIRMED = "supplier_interest_confirmed"
    DEMAND_VERIFIED = "demand_verified"
    BUYER_AUTHORIZATION_OBTAINED = "buyer_authorization_obtained"
    PROCUREMENT_PREPARATION = "procurement_preparation"
    TENDER_ISSUED = "tender_issued"
    BIDS_RECEIVED = "bids_received"
    EVALUATION_COMPLETED = "evaluation_completed"
    AWARD_PENDING = "award_pending"
    CONTRACT_AWARDED = "contract_awarded"
    FEE_EARNED = "fee_earned"
    FEE_INVOICED = "fee_invoiced"
    REVENUE_COLLECTED = "revenue_collected"
    ON_HOLD = "on_hold"
    DISQUALIFIED = "disqualified"
    LOST = "lost"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class RevenueState(str, enum.Enum):
    PENDING_AGREEMENT = "pending_agreement"
    AGREED = "agreed"
    EARNED = "earned"
    INVOICED = "invoiced"
    COLLECTED = "collected"
    DISPUTED = "disputed"
    WRITTEN_OFF = "written_off"


class FeeModel(str, enum.Enum):
    FIXED = "fixed"
    PERCENTAGE = "percentage"
    SAVINGS_BASED = "savings_based"


class MarketplaceCategoryType(str, enum.Enum):
    TRADE = "trade"             # subcontracting
    MATERIAL = "material"       # materials procurement
    EQUIPMENT = "equipment"     # equipment rentals


class ApprovalStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class AgentRunStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BUDGET_EXCEEDED = "budget_exceeded"
    BLOCKED_AWAITING_APPROVAL = "blocked_awaiting_approval"
    CANCELLED = "cancelled"


# ─────────────────────────────────────────────────────────────────────
# Tenancy
# ─────────────────────────────────────────────────────────────────────

class Organization(Base):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    # Global emergency stop: when true the worker claims no runs for this org.
    agents_paused: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    # Operator overrides for match scoring weights; {} = defaults (services/matching_service.py).
    matching_weights: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
    # Who outreach is from: legal_name, mailing_address, reply_email, phone. Required by
    # CASL on every commercial message, so nothing can be drafted until it is filled in.
    sender_profile: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
    # Autopilot: {"enabled": bool, "research_dollars_per_day": number, "min_project_value": number}.
    autopilot: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)

    users = relationship("User", back_populates="organization")


class User(Base):
    __tablename__ = "users"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default=UserRole.OPERATOR.value, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Sign-in lockout: consecutive wrong passwords, and until when sign-in is refused.
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    organization = relationship("Organization", back_populates="users")


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    device_info: Mapped[str] = mapped_column(String(255), default="")
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# ─────────────────────────────────────────────────────────────────────
# Marketplace categorisation
# ─────────────────────────────────────────────────────────────────────

class MarketplaceCategory(Base):
    __tablename__ = "marketplace_categories"
    __table_args__ = (
        UniqueConstraint("category_type", "slug", name="uq_category_slug_type"),
    )

    category_type: Mapped[str] = mapped_column(String(32), nullable=False)  # trade | material | equipment
    slug: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("marketplace_categories.id"), nullable=True
    )
    description: Mapped[str] = mapped_column(Text, default="")


# ─────────────────────────────────────────────────────────────────────
# Supply-side — companies, capabilities, contacts
# ─────────────────────────────────────────────────────────────────────

class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        Index("ix_companies_status", "participation_status"),
        Index("ix_companies_name_lower", text("lower(legal_name)")),
        Index("ix_companies_org_name_key", "organization_id", "name_key"),
        Index(
            "ix_companies_name_key_trgm",
            "name_key",
            postgresql_using="gin",
            postgresql_ops={"name_key": "gin_trgm_ops"},
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    legal_name: Mapped[str] = mapped_column(String(500), nullable=False)
    # Legal name without punctuation or legal suffixes; identity for dedupe.
    name_key: Mapped[str] = mapped_column(String(500), default="", server_default="", nullable=False)
    operating_name: Mapped[str] = mapped_column(String(500), default="")
    business_type: Mapped[str] = mapped_column(String(100), default="")

    website: Mapped[str] = mapped_column(String(500), default="")
    public_email: Mapped[str] = mapped_column(String(255), default="")
    public_phone: Mapped[str] = mapped_column(String(64), default="")

    # Address + geographic coverage
    address_line1: Mapped[str] = mapped_column(String(255), default="")
    address_line2: Mapped[str] = mapped_column(String(255), default="")
    city: Mapped[str] = mapped_column(String(100), default="")
    province: Mapped[str] = mapped_column(String(100), default="")
    postal_code: Mapped[str] = mapped_column(String(32), default="")
    country: Mapped[str] = mapped_column(String(100), default="Canada")
    latitude: Mapped[float | None] = mapped_column(Numeric(10, 7), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Numeric(10, 7), nullable=True)
    service_area_json: Mapped[dict] = mapped_column(JSONB, default=dict)  # GeoJSON

    # Classification
    estimated_size: Mapped[str] = mapped_column(String(64), default="")       # micro | small | mid | large
    employee_count_estimate: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Lifecycle
    participation_status: Mapped[str] = mapped_column(
        String(32), default=CompanyStatus.DISCOVERED.value, nullable=False
    )
    verification_status: Mapped[str] = mapped_column(String(32), default=ConfidenceTier.INFERRED.value)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Semantic search vector (populated by embedding worker); nullable so the
    # schema does not require pgvector at the ORM import level. The migration
    # adds the real pgvector column.
    description_summary: Mapped[str] = mapped_column(Text, default="")

    # Set when the company itself confirmed its profile on its private page.
    profile_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    profile_confirmed_by: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)

    # Web research (agents/research.py). "" = never researched.
    researched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    research_status: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)  # researched | no_match | error
    research_note: Mapped[str] = mapped_column(String(500), default="", server_default="", nullable=False)

    capabilities = relationship("CompanyCapability", back_populates="company", cascade="all, delete-orphan")
    contacts = relationship("Contact", back_populates="company", cascade="all, delete-orphan")


class CompanyCapability(Base):
    __tablename__ = "company_capabilities"
    __table_args__ = (
        UniqueConstraint("company_id", "category_id", name="uq_company_capability"),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("marketplace_categories.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    description: Mapped[str] = mapped_column(Text, default="")
    verified: Mapped[bool] = mapped_column(Boolean, default=False)

    company = relationship("Company", back_populates="capabilities")


class Contact(Base):
    __tablename__ = "contacts"
    __table_args__ = (
        Index("ix_contacts_company", "company_id"),
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
    )
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role_title: Mapped[str] = mapped_column(String(255), default="")
    email: Mapped[str] = mapped_column(String(255), default="")
    phone: Mapped[str] = mapped_column(String(64), default="")
    source_url: Mapped[str] = mapped_column(String(1024), default="")
    verification_status: Mapped[str] = mapped_column(String(32), default=ConfidenceTier.INFERRED.value)
    outreach_eligible: Mapped[bool] = mapped_column(Boolean, default=False)

    company = relationship("Company", back_populates="contacts")


class Consent(Base):
    """Opt-in / suppression per contact + channel. CASL / PIPEDA record."""

    __tablename__ = "consents"
    __table_args__ = (
        UniqueConstraint("contact_id", "channel", name="uq_contact_channel"),
    )

    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("contacts.id", ondelete="CASCADE"),
        nullable=False,
    )
    channel: Mapped[str] = mapped_column(String(32), nullable=False)  # email | phone | sms
    status: Mapped[str] = mapped_column(String(32), nullable=False)   # granted | suppressed | expired
    basis: Mapped[str] = mapped_column(String(100), default="")       # express | implied | public_disclosure
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_note: Mapped[str] = mapped_column(Text, default="")
    # Where the basis can be checked (e.g. the page publishing the address).
    source_url: Mapped[str] = mapped_column(String(1024), default="", server_default="", nullable=False)
    recorded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


# ─────────────────────────────────────────────────────────────────────
# Demand-side — developments and milestones
# ─────────────────────────────────────────────────────────────────────

class Development(Base):
    __tablename__ = "developments"
    __table_args__ = (
        Index("ix_developments_status", "status"),
        Index("ix_developments_municipality", "municipality"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    address: Mapped[str] = mapped_column(String(500), default="")
    municipality: Mapped[str] = mapped_column(String(100), default="HRM")
    province: Mapped[str] = mapped_column(String(100), default="Nova Scotia")
    latitude: Mapped[float | None] = mapped_column(Numeric(10, 7), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Numeric(10, 7), nullable=True)

    development_type: Mapped[str] = mapped_column(String(100), default="")  # residential | mixed_use | commercial | infra
    residential_units: Mapped[int | None] = mapped_column(Integer, nullable=True)
    square_footage: Mapped[int | None] = mapped_column(Integer, nullable=True)
    floors: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_project_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    estimated_project_value_low: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    estimated_project_value_high: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)

    status: Mapped[str] = mapped_column(String(32), default=DevelopmentStatus.PLANNED.value, nullable=False)
    planning_application_status: Mapped[str] = mapped_column(String(100), default="")
    building_permit_status: Mapped[str] = mapped_column(String(100), default="")
    construction_start_estimate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completion_estimate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    confidence: Mapped[str] = mapped_column(String(32), default=ConfidenceTier.INFERRED.value)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(500), index=True, default="")
    # The developer / owner, once an operator has identified them.
    buyer_company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", name="fk_developments_buyer_company", ondelete="SET NULL"), nullable=True
    )
    buyer_brief_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    participants = relationship("DevelopmentParticipant", back_populates="development", cascade="all, delete-orphan")
    milestones = relationship("ProjectMilestone", back_populates="development", cascade="all, delete-orphan")
    requirements = relationship("ProcurementRequirement", back_populates="development", cascade="all, delete-orphan")


class DevelopmentParticipant(Base):
    __tablename__ = "development_participants"
    __table_args__ = (
        UniqueConstraint("development_id", "company_id", "role", name="uq_participant"),
    )

    development_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("developments.id", ondelete="CASCADE"),
        nullable=False,
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(100), nullable=False)
    confidence: Mapped[str] = mapped_column(String(32), default=ConfidenceTier.INFERRED.value)

    development = relationship("Development", back_populates="participants")


class ProjectMilestone(Base):
    __tablename__ = "project_milestones"

    development_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("developments.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    signal_type: Mapped[str] = mapped_column(String(100), nullable=False)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[str] = mapped_column(String(32), default=ConfidenceTier.INFERRED.value)

    development = relationship("Development", back_populates="milestones")


# ─────────────────────────────────────────────────────────────────────
# Procurement requirements
# ─────────────────────────────────────────────────────────────────────

class ProcurementRequirement(Base):
    __tablename__ = "procurement_requirements"

    development_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("developments.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    buyer_company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=True,
    )
    buyer_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("contacts.id", ondelete="SET NULL"),
        nullable=True,
    )
    marketplace_category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("marketplace_categories.id", ondelete="RESTRICT"),
        nullable=False,
    )

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")

    # Whether this is a signal, an inference, buyer-confirmed, or authorized
    requirement_tier: Mapped[str] = mapped_column(String(32), default=ConfidenceTier.INFERRED.value)

    estimated_value_low: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    estimated_value_high: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    estimated_timing_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    estimated_timing_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # The buyer's own answer, given on their private confirmation page.
    buyer_token_hash: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    buyer_token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    buyer_response: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)  # authorized | need_only | not_needed
    buyer_responder_name: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    buyer_response_note: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    buyer_responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    development = relationship("Development", back_populates="requirements")


# ─────────────────────────────────────────────────────────────────────
# Opportunities, matches, communications
# ─────────────────────────────────────────────────────────────────────

class Opportunity(Base):
    __tablename__ = "opportunities"
    __table_args__ = (
        Index("ix_opportunities_stage", "stage"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    requirement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("procurement_requirements.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)

    stage: Mapped[str] = mapped_column(String(64), default=OpportunityStage.DISCOVERED.value, nullable=False)
    confidence: Mapped[str] = mapped_column(String(32), default=ConfidenceTier.INFERRED.value)

    recommended_next_action: Mapped[str] = mapped_column(Text, default="")
    monetization_model: Mapped[str] = mapped_column(String(32), default=FeeModel.PERCENTAGE.value)
    assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    matches = relationship("OpportunityMatch", back_populates="opportunity", cascade="all, delete-orphan")
    communications = relationship("Communication", back_populates="opportunity", cascade="all, delete-orphan")


class OpportunityMatch(Base):
    __tablename__ = "opportunity_matches"
    __table_args__ = (
        UniqueConstraint("opportunity_id", "company_id", name="uq_opportunity_company"),
    )

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    score: Mapped[float] = mapped_column(Numeric(6, 3), nullable=False)
    # Position on the shortlist (1 = first). Companies that said they are interested come first, then by score.
    rank: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    evidence_completeness: Mapped[float] = mapped_column(Numeric(6, 3), default=0)
    explanation: Mapped[str] = mapped_column(Text, default="")
    # Per-factor values behind the score (null = unknown), for the explanation UI.
    features_json: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
    missing_qualifications_json: Mapped[list] = mapped_column(JSONB, default=list)
    risk_flags_json: Mapped[list] = mapped_column(JSONB, default=list)
    recommended_next_action: Mapped[str] = mapped_column(Text, default="")

    opportunity = relationship("Opportunity", back_populates="matches")


class Communication(Base):
    __tablename__ = "communications"
    __table_args__ = (
        Index("ix_communications_opp", "opportunity_id"),
    )

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
    )
    direction: Mapped[str] = mapped_column(String(16), nullable=False)   # outbound | inbound
    channel: Mapped[str] = mapped_column(String(32), nullable=False)     # email | phone | portal
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True
    )
    subject: Mapped[str] = mapped_column(String(500), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="draft")     # draft | pending_approval | sent | failed | received
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("approval_requests.id", ondelete="SET NULL"), nullable=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    external_message_id: Mapped[str] = mapped_column(String(255), default="")

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="SET NULL"), nullable=True
    )
    purpose: Mapped[str] = mapped_column(String(32), default="supplier_interest", server_default="supplier_interest", nullable=False)  # supplier_interest | buyer_verification
    to_email: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    drafted_by: Mapped[str] = mapped_column(String(16), default="template", server_default="template", nullable=False)  # template | model
    sent_method: Mapped[str] = mapped_column(String(16), default="", server_default="", nullable=False)  # provider | manual
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Outcome of the recipient's reply, logged by an operator.
    reply_outcome: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)  # interested | not_interested | unsubscribe | other
    reply_note: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    opportunity = relationship("Opportunity", back_populates="communications")


# ─────────────────────────────────────────────────────────────────────
# Procurement events, documents, invitations, bids
# ─────────────────────────────────────────────────────────────────────

class ProcurementEvent(Base):
    __tablename__ = "procurement_events"

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)  # rfp | rfq
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    scope_summary: Mapped[str] = mapped_column(Text, default="")
    submission_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    buyer_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="draft")  # draft | awaiting_buyer | buyer_approved | issued | closed | cancelled

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # What every bid must include; shown to the buyer and to suppliers.
    requirements_text: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    # Buyer sign-off link: only the hash of the token is stored.
    buyer_token_hash: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    buyer_token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    buyer_approver_name: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    buyer_change_request: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CompanyInterest(Base):
    """What a company said about one opportunity on its private page."""

    __tablename__ = "company_interests"
    __table_args__ = (UniqueConstraint("company_id", "opportunity_id", name="uq_company_interest"),)

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True, nullable=False
    )
    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("opportunities.id", ondelete="CASCADE"), index=True, nullable=False
    )
    response: Mapped[str] = mapped_column(String(32), nullable=False)  # interested | not_interested
    responded_by: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)


class Attachment(Base):
    """A file on a request for quotes (owner_type "procurement_event") or on a bid ("bid")."""

    __tablename__ = "attachments"
    __table_args__ = (Index("ix_attachments_owner", "owner_type", "owner_id"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    owner_type: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    media_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # Random name of the file inside UPLOAD_DIR; never derived from the user's filename.
    storage_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class Clarification(Base):
    """A supplier's question on a request for quotes, and the answer once given.

    Unpublished rows are visible only to the asker and to operators. A
    published answer is shown to every invited supplier without naming the asker.
    """

    __tablename__ = "clarifications"

    procurement_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("procurement_events.id", ondelete="CASCADE"), index=True, nullable=False
    )
    invitation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invitations.id", ondelete="SET NULL"), nullable=True
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)


class ProcurementDocument(Base):
    __tablename__ = "procurement_documents"

    procurement_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("procurement_events.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False)   # drawing | spec | addendum | scope | other
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    object_storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    media_type: Mapped[str] = mapped_column(String(100), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)


class Invitation(Base):
    __tablename__ = "invitations"
    __table_args__ = (
        UniqueConstraint("procurement_event_id", "company_id", name="uq_invite"),
    )

    procurement_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("procurement_events.id", ondelete="CASCADE"),
        nullable=False,
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True
    )
    token_hash: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="invited")  # invited | opened | declined | submitted
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Bid(Base):
    __tablename__ = "bids"
    __table_args__ = (
        Index("ix_bids_event_company", "procurement_event_id", "company_id"),
    )

    procurement_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("procurement_events.id", ondelete="CASCADE"),
        nullable=False,
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    total_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="CAD")
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payload_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    documents_json: Mapped[list] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(String(32), default="submitted")


class BidEvaluation(Base):
    __tablename__ = "bid_evaluations"

    procurement_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("procurement_events.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    comparison_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    shortlist_json: Mapped[list] = mapped_column(JSONB, default=list)
    recommendation_text: Mapped[str] = mapped_column(Text, default="")
    created_by_agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )


class Transaction(Base):
    __tablename__ = "transactions"

    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    winning_bid_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bids.id", ondelete="SET NULL"), nullable=True
    )
    awarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    awarded_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="CAD")
    status: Mapped[str] = mapped_column(String(32), default="awarded")
    # Who at the buyer made the award decision, as recorded by the operator.
    decided_by: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    decision_note: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)


class RevenueRecord(Base):
    __tablename__ = "revenue_records"

    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    fee_model: Mapped[str] = mapped_column(String(32), nullable=False)
    agreed_fee: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    agreed_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 3), nullable=True)
    earned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invoiced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state: Mapped[str] = mapped_column(String(32), default=RevenueState.PENDING_AGREEMENT.value)
    agreement_document_key: Mapped[str] = mapped_column(String(1024), default="")
    # Fee amount fixed when the fee is marked earned (computed in code, never by a model).
    earned_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    agreement_note: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    collection_reference: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)


# ─────────────────────────────────────────────────────────────────────
# Provenance — sources + evidence
# ─────────────────────────────────────────────────────────────────────

class Source(Base):
    __tablename__ = "sources"

    url: Mapped[str] = mapped_column(String(2048), default="")
    document_key: Mapped[str] = mapped_column(String(1024), default="")  # S3 key if source is an uploaded doc
    publisher: Mapped[str] = mapped_column(String(255), default="")
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    usage_restrictions: Mapped[str] = mapped_column(String(500), default="")
    hash: Mapped[str] = mapped_column(String(128), index=True, default="")


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (
        Index("ix_evidence_entity", "entity_type", "entity_id"),
    )

    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    field_name: Mapped[str] = mapped_column(String(128), nullable=False)
    extracted_value: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[str] = mapped_column(String(32), default=ConfidenceTier.INFERRED.value)
    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sources.id", ondelete="RESTRICT"), nullable=False
    )
    extracted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    extracted_by_agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )


# ─────────────────────────────────────────────────────────────────────
# Agents, approvals, audit
# ─────────────────────────────────────────────────────────────────────

class EntityAlias(Base):
    """An identity key that now belongs to another record (after a merge).

    Lets discovery recognise a merged-away record instead of recreating it.
    """

    __tablename__ = "entity_aliases"
    __table_args__ = (
        UniqueConstraint("organization_id", "entity_type", "alias_key", name="uq_entity_alias"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    alias_key: Mapped[str] = mapped_column(String(500), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True, nullable=False)


class DuplicateCandidate(Base):
    """Two records that may describe the same real-world entity.

    Raised by the resolution scan; an operator merges or dismisses it.
    `entity_a_id` is always the smaller id so a pair is stored once.
    """

    __tablename__ = "duplicate_candidates"
    __table_args__ = (
        UniqueConstraint("entity_type", "entity_a_id", "entity_b_id", name="uq_duplicate_pair"),
        Index("ix_duplicates_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)  # development | company
    entity_a_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    entity_b_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    score: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    reason: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)  # pending | merged | dismissed
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)



class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key", name="uq_agent_idempotency"),
        Index("ix_agent_runs_status", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    agent: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=AgentRunStatus.QUEUED.value)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    inputs_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    outputs_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    error_message: Mapped[str] = mapped_column(Text, default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    token_cost: Mapped[int] = mapped_column(Integer, default=0)
    dollar_cost: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0)
    wall_seconds: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        Index("ix_approval_status", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    proposed_action_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    supporting_evidence_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    affected_parties_json: Mapped[list] = mapped_column(JSONB, default=list)
    risk_flags_json: Mapped[list] = mapped_column(JSONB, default=list)

    status: Mapped[str] = mapped_column(String(32), default=ApprovalStatus.PENDING.value)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    operator_note: Mapped[str] = mapped_column(Text, default="")

    # Loose linkage — an approval may be about an opportunity, a communication,
    # a procurement event, etc. We store a (type, id) pair to keep the table
    # polymorphic without a hard FK web.
    target_type: Mapped[str] = mapped_column(String(64), default="")
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_entity", "entity_type", "entity_id"),
    )

    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=True
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    before_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    after_json: Mapped[dict] = mapped_column(JSONB, default=dict)
    note: Mapped[str] = mapped_column(Text, default="")
