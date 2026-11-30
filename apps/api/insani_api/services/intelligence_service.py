"""Market intelligence: which trade packages a development will probably need.

Deterministic rules over the few structured facts a permit record carries
(type, storeys, units, declared value). An LLM would have nothing more to
read, so none is used. Everything produced here is an *inference*:

- the requirement tier is `inferred`, never a tender (working rule 6);
- package values are a rule-of-thumb share of the applicant's declared
  project value and are marked "do not use in external communication".
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.models import (
    AuditLog,
    Development,
    MarketplaceCategory,
    Opportunity,
    ProcurementRequirement,
)

# Trade -> typical share of total construction cost (percent). Rule of thumb,
# deliberately round; used only to size a package to the nearest order.
_MULTI_STOREY = {
    "general_contracting": 100, "excavation": 3, "concrete": 14, "structural_steel": 3, "masonry": 3,
    "roofing": 2, "glazing": 6, "drywall": 6, "insulation": 2, "flooring": 3, "painting": 2,
    "plumbing": 5, "hvac": 7, "mechanical": 3, "electrical": 9, "fire_protection": 2,
    "landscaping": 1.5, "paving": 1.5,
}
_NON_RESIDENTIAL = {**_MULTI_STOREY, "structural_steel": 10, "concrete": 10, "drywall": 4, "flooring": 2}
_LOW_RISE = {
    "general_contracting": 100, "excavation": 4, "concrete": 10, "roofing": 4, "electrical": 7,
    "plumbing": 6, "hvac": 6, "drywall": 6, "insulation": 3, "flooring": 4, "painting": 2, "landscaping": 2,
}
_SUBDIVISION = {"excavation": None, "paving": None, "concrete": None, "electrical": None, "landscaping": None}
# Materials: share of construction cost that is the material itself (rule of thumb).
_MATERIALS_BUILDING = {
    "concrete": 5, "steel": 4, "electrical_supplies": 4, "mechanical_equipment": 5, "windows_doors": 4,
    "insulation": 1, "plumbing_supplies": 2, "roofing_materials": 1, "drywall": 2,
}
_MATERIALS_LOW_RISE = {"concrete": 4, "lumber": 8, "windows_doors": 4, "insulation": 2, "roofing_materials": 2,
                       "drywall": 2, "electrical_supplies": 3, "plumbing_supplies": 3}
_MATERIALS_SUBDIVISION = {"concrete": None}
# Equipment: rental needs. No value is estimated; durations are unknown.
_EQUIPMENT_BUILDING = ("excavators", "scissor_lifts", "boom_lifts", "generators", "compactors", "forklifts",
                       "temporary_site_infrastructure")
_EQUIPMENT_SITE = ("excavators", "skid_steers", "compactors", "temporary_site_infrastructure")
CRANE_FROM_STOREYS = 6
MARKETPLACES = ("trade", "material", "equipment")
_NOUN = {"trade": "work", "material": "as a material", "equipment": "on hire"}

# A general contractor is usually in place once a permit is issued.
_GC_STILL_OPEN = {"planned", "applied", "approved"}
VALUE_SPREAD = (Decimal("0.6"), Decimal("1.4"))
# A declared value this far above what the building could cost is a data-entry
# error at the source (one detached house is on record at $775M). Such a
# project gets no opportunities until a person has looked at it.
MAX_PLAUSIBLE_VALUE_PER_UNIT = 15_000_000
NEXT_ACTION = "Review the ranked companies, then verify the need with the developer before any outreach."


@dataclass
class Package:
    slug: str
    share: float | None
    basis: str
    kind: str = "trade"  # trade | material | equipment


def infer_packages(dev: Development, marketplaces: tuple[str, ...] = ("trade",)) -> tuple[list[Package], str]:
    """(packages, reason nothing was inferred). Pure function of the development row."""
    kind = dev.development_type or ""
    floors, units = dev.floors or 0, dev.residential_units or 0
    if kind == "subdivision":
        table, shape = _SUBDIVISION, f"a subdivision of about {units or 'an unknown number of'} lots"
    elif kind in ("commercial", "industrial", "institutional"):
        table, shape = _NON_RESIDENTIAL, f"a {kind} building" + (f" of {floors} storeys" if floors else "")
    elif kind in ("residential", "mixed_use") and (floors >= 4 or units >= 12):
        table, shape = _MULTI_STOREY, f"a {floors or '?'}-storey {kind.replace('_', '-')} building with {units or '?'} units"
    elif kind in ("residential", "mixed_use"):
        table, shape = _LOW_RISE, f"a low-rise {kind.replace('_', '-')} project"
    else:
        return [], "development type unknown"
    value = float(dev.estimated_project_value_high or 0)
    if kind in ("residential", "mixed_use") and value / max(units, 1) > MAX_PLAUSIBLE_VALUE_PER_UNIT and floors < 4:
        return [], "declared value implausible"
    packages: list[Package] = []
    if "trade" in marketplaces:
        packages += [
            Package(slug, share, shape)
            for slug, share in table.items()
            if slug != "general_contracting" or dev.status in _GC_STILL_OPEN
        ]
    if "material" in marketplaces:
        materials = (
            _MATERIALS_SUBDIVISION if kind == "subdivision"
            else _MATERIALS_LOW_RISE if table is _LOW_RISE else _MATERIALS_BUILDING
        )
        packages += [Package(slug, share, shape, "material") for slug, share in materials.items()]
    if "equipment" in marketplaces:
        equipment = list(_EQUIPMENT_SITE if kind == "subdivision" or table is _LOW_RISE else _EQUIPMENT_BUILDING)
        if floors >= CRANE_FROM_STOREYS:
            equipment.append("cranes")
        packages += [Package(slug, None, shape, "equipment") for slug in equipment]
    return packages, ""


async def generate(
    db: AsyncSession,
    organization_id: uuid.UUID,
    *,
    min_value: int = 10_000_000,
    min_units: int = 50,
    development_ids: list[uuid.UUID] | None = None,
    marketplaces: tuple[str, ...] = ("trade",),
    agent_run_id: uuid.UUID | None = None,
) -> dict[str, int]:
    """Create inferred requirements and their opportunities. Safe to re-run."""
    stmt = select(Development).where(Development.organization_id == organization_id)
    if development_ids:
        stmt = stmt.where(Development.id.in_(development_ids))
    else:
        stmt = stmt.where(
            or_(
                Development.estimated_project_value_high >= min_value,
                Development.residential_units >= min_units,
            ),
            Development.name.not_like("MOCK%"),
        )
    devs = (await db.execute(stmt.order_by(Development.created_at, Development.id))).scalars().all()
    categories = {(c.category_type, c.slug): c for c in (await db.execute(select(MarketplaceCategory))).scalars()}
    out = {"developments": len(devs), "skipped_unknown_type": 0, "skipped_implausible_value": 0, "requirements_created": 0,
           "opportunities_created": 0, "already_existed": 0}
    for dev in devs:
        packages, reason = infer_packages(dev, marketplaces)
        if reason:
            out["skipped_implausible_value" if "implausible" in reason else "skipped_unknown_type"] += 1
            continue
        existing = set(
            (await db.execute(
                select(ProcurementRequirement.marketplace_category_id).where(
                    ProcurementRequirement.development_id == dev.id
                )
            )).scalars()
        )
        value = dev.estimated_project_value_high
        for pkg in packages:
            cat = categories.get((pkg.kind, pkg.slug))
            if cat is None:
                continue
            if cat.id in existing:
                out["already_existed"] += 1
                continue
            low = high = None
            sizing = (
                "No value is estimated for equipment hire; rental periods are not known."
                if pkg.kind == "equipment"
                else "No package value is estimated because the project has no declared value."
            )
            if value is not None and pkg.share is not None:
                base = Decimal(value) * Decimal(str(pkg.share)) / 100
                low, high = (base * VALUE_SPREAD[0]).quantize(Decimal("1")), (base * VALUE_SPREAD[1]).quantize(Decimal("1"))
                sizing = (
                    f"Package value is a rule-of-thumb {pkg.share:g}% of the applicant's declared project value "
                    f"(${value:,.0f}), ±40%. Do not use in external communication."
                )
            label = {"trade": cat.name, "material": f"{cat.name} (materials)", "equipment": f"{cat.name} (hire)"}[pkg.kind]
            title = f"{label} — {dev.name}"[:500]
            requirement = ProcurementRequirement(
                development_id=dev.id,
                marketplace_category_id=cat.id,
                title=title,
                description=(
                    f"Inferred, not confirmed by the buyer. Basis: the municipal record describes {pkg.basis}; "
                    f"projects of that kind normally need {cat.name.lower()} {_NOUN[pkg.kind]}. {sizing}"
                ),
                requirement_tier="inferred",
                estimated_value_low=low,
                estimated_value_high=high,
            )
            db.add(requirement)
            await db.flush()
            opp = Opportunity(
                organization_id=organization_id, requirement_id=requirement.id, title=title,
                confidence="inferred", recommended_next_action=NEXT_ACTION,
            )
            db.add(opp)
            await db.flush()
            db.add(
                AuditLog(
                    organization_id=organization_id, action="opportunity.generated", entity_type="opportunity",
                    entity_id=opp.id, after_json={"development_id": str(dev.id), "category": f"{pkg.kind}:{pkg.slug}",
                                                  "agent_run_id": str(agent_run_id) if agent_run_id else None},
                )
            )
            out["requirements_created"] += 1
            out["opportunities_created"] += 1
    await db.flush()
    return out
