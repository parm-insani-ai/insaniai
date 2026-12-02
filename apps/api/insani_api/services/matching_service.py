"""Ranks companies against an opportunity. Deterministic and explainable.

Six factors, each 0..1 or unknown, combined with operator-set weights:

    scope           how firmly we know the company does this trade
    geo             based in, or has worked for public bodies in, the Halifax region
    experience      number of public construction awards
    size            typical award size against the estimated package value
    qualifications  certifications found on a page (nothing else is known yet)
    timing          how recently the company won public work (an activity proxy)

An unknown factor contributes nothing to the score: unknown is never treated
as good. `evidence_completeness` reports separately how much of the weight
rested on known facts, so a strong score on thin evidence is visible as such.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.models import (
    Company,
    CompanyCapability,
    CompanyInterest,
    Evidence,
    MarketplaceCategory,
    Opportunity,
    OpportunityMatch,
    Organization,
    ProcurementRequirement,
)
from insani_api.services import opportunity_state

DEFAULT_WEIGHTS = {"scope": 30, "geo": 20, "experience": 20, "size": 10, "qualifications": 10, "timing": 10}
FACTOR_LABELS = {
    "scope": "Trade fit", "geo": "Location", "experience": "Public project experience",
    "size": "Size fit", "qualifications": "Qualifications", "timing": "Recent activity",
}
TOP_N = 10
EXCLUDED_STATUSES = ("inactive", "do_not_contact")
MATCHABLE_STAGES = ("discovered", "researched", "matched")
HALIFAX_REGION = {
    "halifax", "dartmouth", "bedford", "lower sackville", "sackville", "middle sackville", "cole harbour",
    "eastern passage", "timberlea", "hammonds plains", "fall river", "waverley", "beaver bank", "enfield",
    "elmsdale", "porters lake", "musquodoboit harbour", "tantallon", "upper tantallon", "windsor junction",
    "lakeside", "goodwood", "burnside", "herring cove", "lawrencetown", "lake echo", "hubley", "head of st margarets bay",
}
ATLANTIC = {"New Brunswick", "Prince Edward Island", "Newfoundland and Labrador"}


def effective_weights(overrides: dict | None) -> dict[str, float]:
    weights = dict(DEFAULT_WEIGHTS)
    for key, value in (overrides or {}).items():
        if key in weights and isinstance(value, (int, float)) and 0 <= value <= 100:
            weights[key] = float(value)
    return weights


@dataclass
class CompanyFacts:
    id: uuid.UUID
    name: str
    city: str = ""
    province: str = ""
    awards: int | None = None
    award_total: float | None = None
    last_award: date | None = None
    awarding_bodies: str = ""
    certifications: str = ""
    # trade slug -> best tier we hold for it: verified | reported | inferred
    trades: dict[str, str] = field(default_factory=dict)


def score(
    company: CompanyFacts, trade: str, package_value: float | None, weights: dict[str, float], today: date
) -> tuple[float, float, dict[str, float | None], list[str], str]:
    """(score, evidence completeness, factor values, missing, explanation). Pure."""
    f: dict[str, float | None] = {}
    notes: list[str] = []
    missing: list[str] = []

    tier = company.trades.get(trade)  # `trade` is a "type:slug" key, e.g. "trade:electrical", "material:lumber"
    f["scope"] = {"verified": 1.0, "reported": 0.8, "inferred": 0.5}.get(tier or "")
    notes.append({"verified": "trade confirmed by an operator", "reported": "trade stated on a company page",
                  "inferred": "trade only inferred from its name or tenders"}.get(tier or "", ""))
    if tier == "inferred":
        missing.append("Trade is inferred, not stated by the company")

    city = company.city.strip().lower()
    if city in HALIFAX_REGION:
        f["geo"] = 1.0
        notes.append(f"based in {company.city}")
    elif company.province == "Nova Scotia":
        f["geo"] = 0.6
        notes.append(f"based in {company.city or 'Nova Scotia'}, outside the Halifax region")
    elif company.province in ATLANTIC:
        f["geo"] = 0.3
        notes.append(f"based in {company.province}")
    elif company.province:
        f["geo"] = 0.1
        notes.append(f"based in {company.province}")
    elif "halifax" in company.awarding_bodies.lower():
        f["geo"] = 0.7  # location unknown, but it has been awarded work by a Halifax public body
        notes.append("has won work from a Halifax public body (office location unknown)")
        missing.append("Office location unknown")
    else:
        f["geo"] = None
        missing.append("Office location unknown")

    if company.awards:
        f["experience"] = min(1.0, math.log10(1 + company.awards) / 2)  # ~100 awards = full marks
        notes.append(f"{company.awards} public award(s) on record")
    else:
        f["experience"] = None
        missing.append("No public award history")

    if company.awards and company.award_total and package_value:
        typical = company.award_total / company.awards
        f["size"] = max(0.0, 1 - abs(math.log10(typical / package_value)) / 2)  # 100x apart = 0
        notes.append(f"typical award about ${typical:,.0f} against a package near ${package_value:,.0f}")
    else:
        f["size"] = None
        missing.append("Size fit unknown" + ("" if package_value else " (package value not estimated)"))

    if company.certifications:
        f["qualifications"] = 0.8  # stated on a page, not verified
        notes.append(f"states: {company.certifications[:80]}")
    else:
        f["qualifications"] = None
        missing.append("Bonding, insurance and safety certification unknown")

    if company.last_award:
        years = (today - company.last_award).days / 365
        f["timing"] = 1.0 if years <= 1 else 0.6 if years <= 3 else 0.3
        notes.append(f"last public award {company.last_award.isoformat()}")
    else:
        f["timing"] = None

    total = sum(weights.values()) or 1.0
    value = sum(weights[k] * (v or 0.0) for k, v in f.items()) / total
    completeness = sum(weights[k] for k, v in f.items() if v is not None) / total
    text = "; ".join(n for n in notes if n)
    return round(value, 3), round(completeness, 3), f, missing, (text[:1].upper() + text[1:] + ".") if text else ""


async def load_company_facts(db: AsyncSession, organization_id: uuid.UUID) -> dict[uuid.UUID, CompanyFacts]:
    facts = {
        row.id: CompanyFacts(id=row.id, name=row.legal_name, city=row.city or "", province=row.province or "")
        for row in (
            await db.execute(
                select(Company.id, Company.legal_name, Company.city, Company.province).where(
                    Company.organization_id == organization_id,
                    Company.participation_status.not_in(EXCLUDED_STATUSES),
                )
            )
        )
    }
    # What we hold per trade: capability rows say *which* trades, evidence says *how well known*.
    capability = defaultdict(dict)
    for company_id, kind, slug, verified in await db.execute(
        select(CompanyCapability.company_id, MarketplaceCategory.category_type, MarketplaceCategory.slug,
               CompanyCapability.verified)
        .join(MarketplaceCategory, MarketplaceCategory.id == CompanyCapability.category_id)
    ):
        capability[company_id][f"{kind}:{slug}"] = "verified" if verified else "inferred"
    wanted = ("public_construction_awards", "public_construction_award_total_cad", "public_supply_awards",
              "last_public_construction_award", "last_public_supply_award", "awarding_bodies",
              "certifications", "trades")
    for entity_id, name, value, tier in await db.execute(
        select(Evidence.entity_id, Evidence.field_name, Evidence.extracted_value, Evidence.confidence).where(
            Evidence.entity_type == "company", Evidence.field_name.in_(wanted)
        )
    ):
        c = facts.get(entity_id)
        if c is None:
            continue
        try:
            if name in ("public_construction_awards", "public_supply_awards"):
                c.awards = max(c.awards or 0, int(value))
            elif name == "public_construction_award_total_cad":
                c.award_total = max(c.award_total or 0.0, float(value))
            elif name in ("last_public_construction_award", "last_public_supply_award"):
                c.last_award = max(c.last_award or date.min, date.fromisoformat(value[:10]))
            elif name == "awarding_bodies":
                c.awarding_bodies = value
            elif name == "certifications":
                c.certifications = value
            elif name == "trades" and tier in ("reported", "verified", "confirmed"):
                for key in (f"trade:{s.strip()}" for s in value.split(",")):
                    if capability[entity_id].get(key) == "inferred":
                        capability[entity_id][key] = "reported"
        except ValueError:
            continue  # a malformed evidence value is ignored, not guessed at
    for company_id, trades in capability.items():
        if company_id in facts:
            facts[company_id].trades = trades
    return facts


async def match(
    db: AsyncSession,
    organization_id: uuid.UUID,
    *,
    opportunity_ids: list[uuid.UUID] | None = None,
    top_n: int = TOP_N,
) -> dict[str, int]:
    """(Re)compute the ranked shortlist for open opportunities. Safe to re-run."""
    org = (await db.execute(select(Organization).where(Organization.id == organization_id))).scalar_one()
    weights = effective_weights(org.matching_weights)
    stmt = (
        select(Opportunity, ProcurementRequirement, MarketplaceCategory.category_type + ":" + MarketplaceCategory.slug)
        .join(ProcurementRequirement, ProcurementRequirement.id == Opportunity.requirement_id)
        .join(MarketplaceCategory, MarketplaceCategory.id == ProcurementRequirement.marketplace_category_id)
        .where(Opportunity.organization_id == organization_id)
    )
    if opportunity_ids:
        stmt = stmt.where(Opportunity.id.in_(opportunity_ids))
    else:
        stmt = stmt.where(Opportunity.stage.in_(MATCHABLE_STAGES))
    rows = (await db.execute(stmt.order_by(Opportunity.created_at, Opportunity.id))).all()
    facts = await load_company_facts(db, organization_id)
    by_trade: dict[str, list[CompanyFacts]] = defaultdict(list)
    for c in facts.values():
        for slug in c.trades:
            by_trade[slug].append(c)

    # What companies told us on their own page: "not for us" removes them; "interested" puts them first.
    said: dict[uuid.UUID, dict[uuid.UUID, str]] = defaultdict(dict)
    opp_ids = [opp.id for opp, _, _ in rows]
    if opp_ids:
        for opp_id, company_id, answer in await db.execute(
            select(CompanyInterest.opportunity_id, CompanyInterest.company_id, CompanyInterest.response)
            .where(CompanyInterest.opportunity_id.in_(opp_ids))
        ):
            said[opp_id][company_id] = answer
    today = datetime.now(timezone.utc).date()
    out = {"opportunities": len(rows), "matched": 0, "without_candidates": 0, "matches_stored": 0}
    for opp, requirement, trade in rows:
        low, high = requirement.estimated_value_low, requirement.estimated_value_high
        package = float(low + high) / 2 if low is not None and high is not None else None
        answers = said.get(opp.id, {})
        ranked = sorted(
            ((score(c, trade, package, weights, today), c) for c in by_trade.get(trade, [])
             if answers.get(c.id) != "not_interested"),
            key=lambda item: (answers.get(item[1].id) != "interested", -item[0][0], -item[0][1], item[1].name),
        )[:top_n]
        await db.execute(delete(OpportunityMatch).where(OpportunityMatch.opportunity_id == opp.id))
        for position, ((value, completeness, features, missing, explanation), company) in enumerate(ranked, start=1):
            db.add(
                OpportunityMatch(
                    opportunity_id=opp.id, company_id=company.id, score=value, rank=position,
                    evidence_completeness=completeness, explanation=explanation, features_json=features,
                    missing_qualifications_json=missing,
                    risk_flags_json=(["Said it is interested"] if answers.get(company.id) == "interested" else [])
                    + (["Thin evidence"] if completeness < 0.5 else []),
                    recommended_next_action=(
                        "Research this company before relying on the match" if completeness < 0.5 else ""
                    ),
                )
            )
        if not ranked:
            out["without_candidates"] += 1
            continue
        out["matched"] += 1
        out["matches_stored"] += len(ranked)
        for stage in ("researched", "matched"):  # internal stages only; nothing here contacts anyone
            if opp.stage in ("discovered", "researched") and opp.stage != stage:
                await opportunity_state.transition(db, opp, stage, note="Ranked by the matching agent")
    await db.flush()
    return out
