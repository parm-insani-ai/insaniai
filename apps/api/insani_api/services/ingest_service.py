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

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.models import (
    Company,
    CompanyCapability,
    CompanyStatus,
    Development,
    DevelopmentStatus,
    EntityAlias,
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
        ("paving", "Paving and roadwork"), ("demolition", "Demolition"), ("painting", "Painting"),
        ("flooring", "Flooring"), ("masonry", "Masonry"),
        ("general_contracting", "General contracting"),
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


_STREET_ABBREVIATIONS = {
    "street": "st", "road": "rd", "avenue": "ave", "drive": "dr", "boulevard": "blvd",
    "lane": "ln", "court": "crt", "highway": "hwy", "place": "pl", "terrace": "terr",
    "crescent": "cres", "parkway": "pkwy", "square": "sq", "north": "n", "south": "s",
    "east": "e", "west": "w",
}
_ADDRESS_TAIL = {"ns", "nova", "scotia", "canada"}
_LEGAL_WORDS = {
    "ltd", "limited", "inc", "incorporated", "corp", "corporation", "co", "company",
    "llc", "ulc", "lp", "the",
}


def address_key(address: str | None) -> str:
    """'6100 Quinpool Road, Halifax, Nova Scotia' == '6100 quinpool rd halifax'."""
    tokens = _norm(address or "").split()
    while tokens and tokens[-1] in _ADDRESS_TAIL:
        tokens.pop()
    return " ".join(_STREET_ABBREVIATIONS.get(t, t) for t in tokens)


def company_name_key(name: str) -> str:
    """'Harbour Electric Ltd.' == 'HARBOUR ELECTRIC LIMITED' == 'harbour electric'."""
    tokens = _norm((name or "").replace("&", " and ")).split()
    return " ".join([t for t in tokens if t not in _LEGAL_WORDS] or tokens)


def development_dedupe_key(name: str, address: str | None) -> str:
    """Address when known (most stable), otherwise the normalised name."""
    return address_key(address) or _norm(name)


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
    field_confidence: dict[str, str] | None = None,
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
            tier = (field_confidence or {}).get(field, confidence)
            row = existing.get(field)
            if row is None:
                db.add(
                    Evidence(
                        entity_type=entity_type,
                        entity_id=entity_id,
                        field_name=field,
                        extracted_value=str(value),
                        confidence=tier,
                        source_id=src.id,
                        extracted_by_agent_run_id=agent_run_id,
                    )
                )
                written += 1
            else:
                row.extracted_value = str(value)
                row.confidence = tier
    return written


async def _aliased(db: AsyncSession, organization_id: uuid.UUID, model, entity_type: str, key: str):
    """The record that absorbed `key` in an earlier merge, if any."""
    if not key:
        return None
    return (
        await db.execute(
            select(model)
            .join(EntityAlias, EntityAlias.entity_id == model.id)
            .where(
                EntityAlias.organization_id == organization_id,
                EntityAlias.entity_type == entity_type,
                EntityAlias.alias_key == key,
                model.organization_id == organization_id,
            )
        )
    ).scalars().first()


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
    merged_into = None if dev else await _aliased(db, organization_id, Development, "development", key)
    dev = dev or merged_into
    created = dev is None
    if created:
        dev = Development(organization_id=organization_id, name=record.name, dedupe_key=key)
        db.add(dev)

    data = record.model_dump()
    valid_status = {s.value for s in DevelopmentStatus}
    for field in _DEV_FIELDS:
        value = data.get(field)
        if value is None or merged_into is not None:
            continue  # never overwrite known with unknown, or a merge keeper with the merged record
        if field == "status" and value not in valid_status:
            continue
        setattr(dev, field, value)
    if merged_into is None:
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
        field_confidence=record.field_confidence,
    )
    return dev, created


async def upsert_company(
    db: AsyncSession,
    organization_id: uuid.UUID,
    record: CompanyRecord,
    agent_run_id: uuid.UUID | None = None,
) -> tuple[Company, bool]:
    """Returns (company, created). New companies always start as `discovered`."""
    key = company_name_key(record.legal_name)
    company = (
        await db.execute(
            select(Company)
            .where(Company.organization_id == organization_id, Company.name_key == key)
            .order_by(Company.created_at)
        )
    ).scalars().first()
    merged_into = None if company else await _aliased(db, organization_id, Company, "company", key)
    company = company or merged_into
    created = company is None
    if created:
        company = Company(
            organization_id=organization_id,
            legal_name=record.legal_name,
            name_key=key,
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
        if value is not None and merged_into is None:
            setattr(company, field, value)
    if merged_into is None:
        company.verification_status = record.confidence
    company.last_verified_at = datetime.now(timezone.utc)
    await db.flush()

    # Capabilities: only slugs that exist in the category tree are linked.
    wanted = {"trade": record.trades, "material": record.materials, "equipment": record.equipment}
    if any(wanted.values()):
        cats = {
            (c.category_type, c.slug): c
            for c in (await db.execute(select(MarketplaceCategory))).scalars()
        }
        have = {
            c.category_id
            for c in (
                await db.execute(
                    select(CompanyCapability).where(CompanyCapability.company_id == company.id)
                )
            ).scalars()
        }
        for kind, slugs in wanted.items():
            for slug in slugs:
                cat = cats.get((kind, slug))
                if cat and cat.id not in have:
                    db.add(CompanyCapability(company_id=company.id, category_id=cat.id, verified=False))
                    have.add(cat.id)

    await _record_evidence(
        db,
        entity_type="company",
        entity_id=company.id,
        # `country` is a schema default, not something the source stated.
        fields={
            "legal_name": record.legal_name,
            "trades": ", ".join(record.trades),
            "materials": ", ".join(record.materials),
            "equipment": ", ".join(record.equipment),
            **{k: v for k, v in fields.items() if k != "country"},
            **record.extra_facts,
        },
        confidence=record.confidence,
        sources=record.sources,
        agent_run_id=agent_run_id,
        field_confidence={
            **{k: record.extra_confidence for k in record.extra_facts},
            **record.field_confidence,
        },
    )
    return company, created
