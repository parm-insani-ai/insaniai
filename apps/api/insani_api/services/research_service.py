"""Checks a model's company report and stores only what survives.

The model's output is a claim, not a fact. Application code decides what is
kept (working rule 5), and nothing is kept without a source (working rule 1):

- a fact is stored only if its `source_url` is a page the search tools
  actually returned during that request;
- each field has a format check; values that fail are dropped;
- only role mailboxes (info@, office@, ...) are accepted as email, so a
  person's own address is never stored;
- a "low" or "not_found" match stores nothing at all.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from insani_api.adapters.llm.company_research import FACT_FIELDS, normalise_url
from insani_api.models import Company, CompanyCapability, MarketplaceCategory
from insani_api.schemas.agent_io import SourceRef
from insani_api.services.ingest_service import _record_evidence

# Facts with a column on `companies`. The rest are kept as evidence rows only.
_COLUMNS = {
    "website", "operating_name", "address_line1", "city", "province", "postal_code",
    "public_phone", "public_email", "description_summary", "employee_count_estimate",
}
_MAX_LENGTH = {"description_summary": 600, "service_area": 300, "sectors": 300, "certifications": 300}
_ROLE_MAILBOXES = {
    "info", "office", "sales", "contact", "admin", "estimating", "estimates", "hello", "inquiries",
    "enquiries", "general", "service", "services", "reception", "mail", "tenders", "bids", "quotes",
    "support", "accounts", "careers", "dispatch", "projects", "team", "customerservice",
}
_EMAIL = re.compile(r"^([a-z0-9._%+-]+)@([a-z0-9.-]+\.[a-z]{2,})$")
_POSTAL = re.compile(r"^[A-Z]\d[A-Z] ?\d[A-Z]\d$")
_PROVINCES = {
    "ns": "Nova Scotia", "nova scotia": "Nova Scotia", "nb": "New Brunswick", "new brunswick": "New Brunswick",
    "pe": "Prince Edward Island", "pei": "Prince Edward Island", "prince edward island": "Prince Edward Island",
    "nl": "Newfoundland and Labrador", "newfoundland and labrador": "Newfoundland and Labrador",
    "qc": "Quebec", "quebec": "Quebec", "on": "Ontario", "ontario": "Ontario", "mb": "Manitoba",
    "manitoba": "Manitoba", "sk": "Saskatchewan", "saskatchewan": "Saskatchewan", "ab": "Alberta",
    "alberta": "Alberta", "bc": "British Columbia", "british columbia": "British Columbia",
}


def clean_fact(field: str, value: str) -> str | int | None:
    """The stored form of a reported value, or None if it fails its check."""
    text = " ".join((value or "").split())
    if not text or field not in FACT_FIELDS:
        return None
    if field == "website":
        parts = urlsplit(text if "://" in text else f"https://{text}")
        return f"https://{parts.netloc.lower()}" if parts.scheme in ("http", "https") and "." in parts.netloc else None
    if field == "public_email":
        m = _EMAIL.match(text.lower())
        return text.lower() if m and m.group(1) in _ROLE_MAILBOXES else None
    if field == "public_phone":
        digits = re.sub(r"\D", "", text)
        digits = digits[1:] if len(digits) == 11 and digits.startswith("1") else digits
        return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}" if len(digits) == 10 else None
    if field == "postal_code":
        code = text.upper()
        return (code if " " in code else f"{code[:3]} {code[3:]}") if _POSTAL.match(code) else None
    if field == "province":
        return _PROVINCES.get(text.lower().strip("."))
    if field == "founded_year":
        return int(text) if text.isdigit() and 1800 <= int(text) <= datetime.now(timezone.utc).year else None
    if field == "employee_count_estimate":
        digits = re.sub(r"[,\s]", "", text)
        return int(digits) if digits.isdigit() and 0 < int(digits) < 200_000 else None
    return text[: _MAX_LENGTH.get(field, 255)]


async def apply_profile(
    db: AsyncSession,
    company: Company,
    profile: dict[str, Any],
    seen_urls: set[str],
    awards_url: str,
    agent_run_id: uuid.UUID | None = None,
) -> dict[str, int | str]:
    """Store the checked parts of a research report. Returns counts for the run summary."""
    stats: dict[str, int | str] = {"stored": 0, "dropped": 0, "trades": 0, "status": "researched"}
    company.researched_at = datetime.now(timezone.utc)
    company.research_note = str(profile.get("match_reason") or "")[:500]

    if profile.get("match_confidence") not in ("high", "medium"):
        # Not confident it is the same business: keep nothing it reported.
        company.research_status = stats["status"] = "no_match"
        stats["dropped"] = len(profile.get("facts") or [])
        await db.flush()
        return stats
    company.research_status = "researched"

    by_source: dict[str, dict[str, object]] = defaultdict(dict)
    for fact in profile.get("facts") or []:
        field, url = str(fact.get("field") or ""), str(fact.get("source_url") or "")
        value = clean_fact(field, str(fact.get("value") or ""))
        if value is None or not url.startswith("http") or normalise_url(url) not in seen_urls:
            stats["dropped"] += 1  # unsourced, unverifiable, or malformed
            continue
        if field in by_source[url]:
            continue
        by_source[url][field] = value
        stats["stored"] += 1
        # Existing values are never overwritten; a differing finding still shows as evidence.
        if field in _COLUMNS and getattr(company, field) in (None, ""):
            setattr(company, field, value)

    # Trades. Stated on a page the model saw -> `reported`. Concluded from tenders -> `inferred`.
    known = {
        c.slug: c.id
        for c in (
            await db.execute(select(MarketplaceCategory).where(MarketplaceCategory.category_type == "trade"))
        ).scalars()
    }
    stated: dict[str, list[str]] = defaultdict(list)
    from_tenders: list[str] = []
    for trade in profile.get("trades") or []:
        slug, url = str(trade.get("slug") or ""), str(trade.get("source_url") or "")
        if slug not in known:
            stats["dropped"] += 1
        elif trade.get("basis") == "website" and url.startswith("http") and normalise_url(url) in seen_urls:
            stated[url].append(slug)
        elif trade.get("basis") == "tender_history":
            from_tenders.append(slug)
        else:
            stats["dropped"] += 1  # claimed a page as the source but never opened it
    researched = {s for slugs in stated.values() for s in slugs} | set(from_tenders)
    if researched:
        # Replace earlier keyword guesses. Capabilities an operator verified are left alone.
        await db.execute(
            delete(CompanyCapability).where(
                CompanyCapability.company_id == company.id, CompanyCapability.verified.is_(False)
            )
        )
        have = set(
            (await db.execute(
                select(CompanyCapability.category_id).where(CompanyCapability.company_id == company.id)
            )).scalars()
        )
        for slug in sorted(researched):
            if known[slug] not in have:
                db.add(CompanyCapability(company_id=company.id, category_id=known[slug], verified=False))
        stats["trades"] = len(researched)
    for url, slugs in stated.items():
        by_source[url]["trades"] = ", ".join(sorted(set(slugs)))

    for url, fields in by_source.items():
        await _record_evidence(
            db, entity_type="company", entity_id=company.id, fields=fields, confidence="reported",
            sources=[SourceRef(url=url, publisher=urlsplit(url).netloc.removeprefix("www."))],
            agent_run_id=agent_run_id,
        )
    if from_tenders:
        await _record_evidence(
            db, entity_type="company", entity_id=company.id,
            fields={"trades": ", ".join(sorted(set(from_tenders)))}, confidence="inferred",
            sources=[SourceRef(url=awards_url, publisher="Province of Nova Scotia — Awarded Public Tenders "
                               "(Open Government Licence – Nova Scotia)")],
            agent_run_id=agent_run_id,
        )
    await db.flush()
    return stats
