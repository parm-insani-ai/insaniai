"""Ingest of discovered developments and companies, with provenance.

Idempotent: ingesting the same record twice updates the existing row and
does not duplicate sources or evidence. Every stored fact gets an
`evidence` row pointing at a `sources` row.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.models import (
    Company,
    CompanyCapability,
    CompanyStatus,
    Development,
    DevelopmentStatus,
    Evidence,
    MarketplaceCategory,
    Source,
)
from insani_api.schemas.agent_io import CompanyRecord, DevelopmentRecord, SourceRef

# Initial category trees from docs/PRODUCT.md. (type, slug, name)
DEFAULT_CATEGORIES: list[tuple[str, str, str]] = [
    *[("trade", s, n) for s, n in [
        ("electrical", "Electrical"), ("mechanical", "Mechanical"), ("hvac", "HVAC"),
        ("plumbing", "Plumbing"), ("concrete", "Concrete and formwork"),
        ("excavation", "Excavation"), ("roofing", "Roofing"), ("drywall", "Drywall"),
        ("structural_steel", "Structural steel"), ("fire_protection", "Fire protection"),
        ("glazing", "Glazing"), ("insulation", "Insulation"), ("landscaping", "Landscaping"),
    ]],
    *[("material", s, n) for s, n in [
        ("concrete", "Concrete"), ("steel", "Steel"), ("lumber", "Lumber"),
        ("electrical_supplies", "Electrical supplies"),
        ("mechanical_equipment", "Mechanical equipment"),
        ("windows_doors", "Windows and doors"), ("insulation", "Insulation"),
        ("plumbing_supplies", "Plumbing supplies"), ("roofing_materials", "Roofing materials"),
        ("drywall", "Drywall"),
    ]],
    *[("equipment", s, n) for s, n in [
        ("excavators", "Excavators"), ("skid_steers", "Skid steers"), ("cranes", "Cranes"),
        ("scissor_lifts", "Scissor lifts"), ("boom_lifts", "Boom lifts"),
        ("generators", "Generators"), ("compactors", "Compactors"), ("forklifts", "Forklifts"),
        ("temporary_site_infrastructure", "Temporary site infrastructure"),
    ]],
]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def development_dedupe_key(name: str, address: str | None) -> str:
    """Address when known (most stable), otherwise the normalised name."""
    return _norm(address) if address and _norm(address) else _norm(name)


async def ensure_categories(db: AsyncSession) -> int:
    existing = {
        (c.category_type, c.slug)
        for c in (await db.execute(select(MarketplaceCategory))).scalars()
    }
    created = 0
    for ctype, slug, name in DEFAULT_CATEGORIES:
        if (ctype, slug) not in existing:
            db.add(MarketplaceCategory(category_type=ctype, slug=slug, name=name))
            created += 1
    await db.flush()
    return created


async def _get_or_create_source(db: AsyncSession, ref: SourceRef) -> Source:
    digest = hashlib.sha256((ref.url or "").encode()).hexdigest()
    src = (await db.execute(select(Source).where(Source.hash == digest))).scalars().first()
    if src is None:
        src = Source(url=ref.url or "", publisher=ref.publisher or "", hash=digest)
        db.add(src)
        await db.flush()
    return src


async def _record_evidence(
    db: AsyncSession,
    *,
    entity_type: str,
    entity_id: uuid.UUID,
    fields: dict[str, object],
    confidence: str,
    sources: list[SourceRef],
    agent_run_id: uuid.UUID | None,
) -> int:
    """One evidence row per (field, source). Re-ingest updates in place."""
    written = 0
    for ref in sources:
        if not ref.url:
            continue
        src = await _get_or_create_source(db, ref)
        existing = {
            e.field_name: e
            for e in (
                await db.execute(
                    select(Evidence).where(
                        Evidence.entity_type == entity_type,
                        Evidence.entity_id == entity_id,
                        Evidence.source_id == src.id,
                    )
                )
            ).scalars()
        }
        for field, value in fields.items():
            if value is None or value == "":
                continue  # unknown stays unknown: no evidence row
            row = existing.get(field)
            if row is None:
                db.add(
                    Evidence(
                        entity_type=entity_type,
                        entity_id=entity_id,
                        field_name=field,
                        extracted_value=str(value),
                        confidence=confidence,
                        source_id=src.id,
                        extracted_by_agent_run_id=agent_run_id,
                    )
                )
                written += 1
            else:
                row.extracted_value = str(value)
                row.confidence = confidence
    return written


_DEV_FIELDS = [
    "name", "address", "latitude", "longitude", "development_type",
    "residential_units", "square_footage", "floors",
    "estimated_project_value_low", "estimated_project_value_high", "status",
    "planning_application_status", "building_permit_status",
    "construction_start_estimate", "completion_estimate",
]


async def upsert_development(
    db: AsyncSession,
    organization_id: uuid.UUID,
    record: DevelopmentRecord,
    agent_run_id: uuid.UUID | None = None,
) -> tuple[Development, bool]:
    """Returns (development, created)."""
    key = record.dedupe_key or development_dedupe_key(record.name, record.address)
    dev = (
        await db.execute(
            select(Development).where(
                Development.organization_id == organization_id,
                Development.dedupe_key == key,
            )
        )
    ).scalars().first()
    created = dev is None
    if created:
        dev = Development(organization_id=organization_id, name=record.name, dedupe_key=key)
        db.add(dev)

    data = record.model_dump()
    valid_status = {s.value for s in DevelopmentStatus}
    for field in _DEV_FIELDS:
        value = data.get(field)
        if value is None:
            continue  # never overwrite a known value with unknown
        if field == "status" and value not in valid_status:
            continue
        setattr(dev, field, value)
    dev.confidence = record.confidence
    dev.last_verified_at = datetime.now(timezone.utc)
    await db.flush()

    await _record_evidence(
        db,
        entity_type="development",
        entity_id=dev.id,
        fields={f: data.get(f) for f in _DEV_FIELDS},
        confidence=record.confidence,
        sources=record.sources,
        agent_run_id=agent_run_id,
    )
    return dev, created


async def upsert_company(
    db: AsyncSession,
    organization_id: uuid.UUID,
    record: CompanyRecord,
    agent_run_id: uuid.UUID | None = None,
) -> tuple[Company, bool]:
    """Returns (company, created). New companies always start as `discovered`."""
    company = (
        await db.execute(
            select(Company).where(
                Company.organization_id == organization_id,
                func.lower(Company.legal_name) == record.legal_name.lower(),
            )
        )
    ).scalars().first()
    created = company is None
    if created:
        company = Company(
            organization_id=organization_id,
            legal_name=record.legal_name,
            participation_status=CompanyStatus.DISCOVERED.value,
        )
        db.add(company)

    fields = {
        "operating_name": record.operating_name,
        "website": record.website,
        "city": record.city,
        "province": record.province,
        "country": record.country,
        "public_email": record.public_email,
        "public_phone": record.public_phone,
    }
    for field, value in fields.items():
        if value is not None:
            setattr(company, field, value)
    company.verification_status = record.confidence
    company.last_verified_at = datetime.now(timezone.utc)
    await db.flush()

    # Capabilities: only trades that exist in the category tree are linked.
    if record.trades:
        cats = {
            c.slug: c
            for c in (
                await db.execute(
                    select(MarketplaceCategory).where(
                        MarketplaceCategory.category_type == "trade",
                        MarketplaceCategory.slug.in_(record.trades),
                    )
                )
            ).scalars()
        }
        have = {
            c.category_id
            for c in (
                await db.execute(
                    select(CompanyCapability).where(CompanyCapability.company_id == company.id)
                )
            ).scalars()
        }
        for slug in record.trades:
            cat = cats.get(slug)
            if cat and cat.id not in have:
                db.add(CompanyCapability(company_id=company.id, category_id=cat.id, verified=False))

    await _record_evidence(
        db,
        entity_type="company",
        entity_id=company.id,
        # `country` is a schema default, not something the source stated.
        fields={
            "legal_name": record.legal_name,
            "trades": ", ".join(record.trades),
            **{k: v for k, v in fields.items() if k != "country"},
        },
        confidence=record.confidence,
        sources=record.sources,
        agent_run_id=agent_run_id,
    )
    return company, created
