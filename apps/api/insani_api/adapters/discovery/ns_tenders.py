"""Live business source: vendors awarded public construction tenders in Nova Scotia.

Dataset: "Awarded Public Tenders" on the Nova Scotia Open Data Portal
(https://data.novascotia.ca/d/m6ps-8j6u), published under the Open
Government Licence – Nova Scotia v1.1 (commercial use permitted with
attribution; personal information excluded).

What this is: companies with a public construction award on record. It is
NOT a list of every contractor: firms that only do private work never
appear here. A vendor's trades are *inferred* from the wording of the
tenders it won and are stored as such.
"""

from __future__ import annotations

import asyncio
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import httpx

from insani_api.adapters.discovery.arcgis import SourceUnavailable

DATASET_URL = "https://data.novascotia.ca/resource/m6ps-8j6u.json"
DATASET_PAGE = "https://data.novascotia.ca/d/m6ps-8j6u"
PUBLISHER = "Province of Nova Scotia — Awarded Public Tenders"
LICENCE_NAME = "Open Government Licence – Nova Scotia"
LICENCE_URL = "https://novascotia.ca/opendata/licence.asp"
ATTRIBUTION = "Contains information licensed under the Open Government Licence – Nova Scotia"

PAGE_SIZE = 5000
MAX_ROWS = 50_000
TIMEOUT_SECONDS = 60.0
MAX_TRADES_PER_COMPANY = 4

# Trade slug -> words in a tender description that suggest it. Deliberately
# conservative: a vendor with no matching wording gets no trade at all.
TRADE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "paving": ("paving", "repaving", "asphalt", "surface treatment", "chip seal", "line painting", "road resurfacing"),
    "excavation": ("excavat", "grading", "earthwork", "culvert", "ditching", "gravel", "site work", "trenching"),
    "concrete": ("concrete", "sidewalk", "curb", "formwork", "foundation"),
    "roofing": ("roof",),
    "electrical": ("electrical", "lighting", "wiring", "generator", "switchgear", "fire alarm"),
    "hvac": ("hvac", "ventilation", "air condition", "heat pump", "boiler", "chiller", "air handling"),
    "mechanical": ("mechanical", "elevator"),
    "plumbing": ("plumbing", "water heater", "domestic water"),
    "fire_protection": ("sprinkler", "fire suppression", "fire protection"),
    "glazing": ("window", "glazing", "curtain wall", "storefront"),
    "structural_steel": ("structural steel", "steel fabricat", "steel erection"),
    "insulation": ("insulation",),
    "drywall": ("drywall", "gypsum"),
    "landscaping": ("landscap", "sodding", "playground", "tree planting"),
    "demolition": ("demolition", "abatement"),
    "painting": ("painting", "repaint"),
    "flooring": ("flooring", "floor replacement", "carpet"),
    "masonry": ("masonry", "brick", "stonework"),
}
# Trades suggested by the company's own name ("1st Electric", "Versatile Excavations").
NAME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "electrical": ("electric",), "excavation": ("excavat",), "roofing": ("roof",), "paving": ("paving", "asphalt"),
    "plumbing": ("plumbing",), "concrete": ("concrete",), "landscaping": ("landscap",), "painting": ("painting", "painters"),
    "flooring": ("flooring",), "masonry": ("masonry",), "hvac": ("hvac", "refrigeration", "heating"),
    "mechanical": ("mechanical",), "demolition": ("demolition",), "glazing": ("glass", "glazing"),
    "insulation": ("insulation",), "drywall": ("drywall",), "fire_protection": ("sprinkler", "fire protection"),
    "structural_steel": ("steel",),
    "general_contracting": ("construction", "contracting", "contractors", "builders"),
}
# A vendor is only ingested if its name looks like a business. Award records
# also contain private individuals, and personal information is outside the
# licence, so names without any of these markers are skipped, not stored.
_BUSINESS_MARKERS = (
    "ltd", "limited", "inc", "incorporated", "corp", "company", "co", "llc", "ulc", "lp", "llp", "group",
    "services", "service", "enterprises", "enterprise", "construction", "contracting", "contractors",
    "builders", "building", "electric", "electrical", "mechanical", "plumbing", "heating", "roofing",
    "paving", "excavating", "excavation", "excavations", "landscaping", "engineering", "consultants",
    "consulting", "associates", "architects", "architecture", "solutions", "systems", "industries",
    "industrial", "supply", "supplies", "equipment", "rentals", "trucking", "transport", "management",
    "developments", "holdings", "partnership", "canada", "atlantic", "maritime", "scotia", "technologies",
    "environmental", "restoration", "installations", "fabrication", "welding", "carpentry", "renovations",
    "painting", "flooring", "masonry", "concrete", "asphalt", "steel", "glass", "fencing", "drilling",
    "marine", "forestry", "farm", "farms", "university", "college", "council", "society", "association",
    "municipality", "town", "county", "first", "nation", "siding", "windows", "doors", "interiors",
    "electrique", "ltee", "enr", "division", "international", "works", "homes", "projects", "design",
    "corporation", "trenching", "cleaning", "pavement", "markings", "elevator", "elevators", "fence",
    "demolition", "lawn", "landscape", "property", "improvement", "foundations", "refrigeration",
    "hardware", "maintenance", "drywall", "erectors", "lift", "holding", "const", "jv", "care", "pro",
    "hvac", "insulation", "security", "signs", "sign", "communications", "energy", "power", "solar",
    "water", "pumps", "crane", "cranes", "scaffolding", "tile", "cabinets", "kitchens", "woodworking",
    "millwork", "metal", "metals", "aluminum", "coatings", "sealing", "sandblasting", "septic",
    "wells", "tree", "logging", "auto", "automotive", "motors", "chrysler", "ford", "toyota", "leasing",
    "sales", "products", "manufacturing", "technical", "tech", "controls", "automation", "lighting",
    "disposal", "waste", "recycling", "sanitation", "paving", "pavers", "sealcoating", "exteriors",
    "plastering", "stucco", "roofers", "mechanics", "aggregates", "quarries", "sand", "gravel",
    "ventures", "partners", "contractor", "builder", "mfg", "labs", "laboratories", "testing",
    "geotechnical", "surveys", "surveying", "architect", "planning", "studio", "fire", "safety",
)
# Placeholder text some buyers type into the vendor field.
_NOT_A_VENDOR = re.compile(r"^(n/?a|none|no bids?\b.*|not awarded.*|cancelled.*|tbd|unknown)$", re.I)
_OPERATING_AS = re.compile(r"\b(?:o/a|d/b/a|dba|operating as)\b", re.I)
_SPLIT = re.compile(r"[^a-z0-9]+")
_LEGAL = {"ltd", "limited", "inc", "incorporated", "corp", "corporation", "co", "company", "llc", "ulc", "lp", "the"}


def _key(name: str) -> str:
    # Mirrors ingest_service.company_name_key (kept local so adapters do not import services).
    tokens = [t for t in _SPLIT.split(name.lower().replace("&", " and ")) if t]
    return " ".join([t for t in tokens if t not in _LEGAL] or tokens)


def business_name(vendor: str) -> str | None:
    """The business part of a vendor name, or None if it may be a private individual."""
    name = vendor.strip()
    if _NOT_A_VENDOR.match(name):
        return None
    if _OPERATING_AS.search(name):  # "Jane Doe o/a Doe Farm" -> "Doe Farm"
        name = _OPERATING_AS.split(name)[-1].strip(" .,-")
    tokens = [t for t in _SPLIT.split(name.lower()) if t]
    if not tokens:
        return None
    looks_like_business = (
        len(tokens) == 1  # a single word or acronym is a trade name, not a person
        or any(ch.isdigit() for ch in name)
        or "&" in name
        or any(t in _BUSINESS_MARKERS for t in tokens)
    )
    return name if looks_like_business else None


def infer_trades(descriptions: list[str], name: str = "") -> list[str]:
    hits: Counter[str] = Counter()
    low_name = name.lower()
    for slug, words in NAME_KEYWORDS.items():
        if any(w in low_name for w in words):
            hits[slug] += 2  # the company's own name is the stronger signal
    for text in descriptions:
        low = text.lower()
        for slug, words in TRADE_KEYWORDS.items():
            if any(w in low for w in words):
                hits[slug] += 1
    return [slug for slug, _ in hits.most_common(MAX_TRADES_PER_COMPANY)]


def aggregate(rows: list[dict[str, Any]], min_awards: int = 1) -> tuple[list[dict[str, Any]], int]:
    """Collapse award rows into one CompanyRecord input per vendor.

    Returns (records, vendors skipped because the name may be a private individual).
    """
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    skipped: set[str] = set()
    for row in rows:
        vendor = (row.get("vendor") or "").strip()
        if not vendor:
            continue
        name = business_name(vendor)
        if name is None or not _key(name):
            skipped.add(vendor.lower())
            continue
        groups[_key(name)].append({**row, "vendor": name})

    records = []
    for awards in groups.values():
        if len(awards) < min_awards:
            continue
        # Display the spelling used most often ("DEXTER CONSTRUCTION CO. LTD." x243).
        name = Counter(a["vendor"].strip() for a in awards).most_common(1)[0][0]
        total = sum(float(a.get("awarded_amount") or 0) for a in awards)
        last = max((a.get("awarded_date") or "")[:10] for a in awards)
        buyers = Counter((a.get("entity") or "").strip() for a in awards if a.get("entity"))
        trades = infer_trades([a.get("tender_description") or "" for a in awards], name)
        records.append(
            {
                "legal_name": name[:500],
                "trades": trades,
                "confidence": "reported",  # the name as written in award records
                "field_confidence": {"trades": "inferred"},
                "country": None,  # the dataset does not say where the vendor is based
                "extra_facts": {
                    "public_construction_awards": len(awards),
                    "public_construction_award_total_cad": f"{total:.2f}",
                    "last_public_construction_award": last or None,
                    "awarding_bodies": "; ".join(b for b, _ in buyers.most_common(3)),
                },
                "extra_confidence": "verified",  # counts come straight from the province's records
                "sources": [
                    {
                        "url": f"{DATASET_URL}?construction=Y&vendor={quote(name)}",
                        "publisher": f"{PUBLISHER} ({LICENCE_NAME})",
                        "snippet": f"{len(awards)} public construction award(s), most recent {last}"[:500],
                    }
                ],
            }
        )
    records.sort(key=lambda r: -r["extra_facts"]["public_construction_awards"])
    return records, len(skipped)


async def fetch_businesses(
    since_years: int = 5, min_awards: int = 1, client: httpx.AsyncClient | None = None
) -> tuple[list[dict[str, Any]], int]:
    """(company records, vendors skipped as possible private individuals)."""
    since = (datetime.now(timezone.utc) - timedelta(days=365 * since_years)).strftime("%Y-%m-%d")
    owns = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT_SECONDS, headers={"User-Agent": "open-data-client/0.2"})
    rows: list[dict[str, Any]] = []
    try:
        offset = 0
        while offset < MAX_ROWS:
            try:
                resp = await client.get(
                    DATASET_URL,
                    params={
                        "$select": "vendor,tender_description,awarded_amount,awarded_date,entity",
                        "$where": f"construction='Y' AND awarded_date > '{since}'",
                        "$order": ":id",
                        "$limit": PAGE_SIZE,
                        "$offset": offset,
                    },
                )
                resp.raise_for_status()
                page = resp.json()
            except (httpx.HTTPError, ValueError) as exc:
                raise SourceUnavailable(f"Nova Scotia open data request failed: {exc}") from exc
            if not isinstance(page, list):
                raise SourceUnavailable(f"Nova Scotia open data error: {str(page)[:200]}")
            rows.extend(page)
            if len(page) < PAGE_SIZE:
                break
            offset += PAGE_SIZE
            await asyncio.sleep(0.5)
    finally:
        if owns:
            await client.aclose()
    return aggregate(rows, min_awards=min_awards)


def awards_url(vendor: str) -> str:
    return f"{DATASET_URL}?construction=Y&vendor={quote(vendor)}"


async def fetch_awards(vendor: str, limit: int = 30, client: httpx.AsyncClient | None = None) -> list[dict[str, Any]]:
    """The most recent construction awards recorded under exactly this vendor spelling."""
    owns = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT_SECONDS, headers={"User-Agent": "open-data-client/0.2"})
    try:
        resp = await client.get(
            DATASET_URL,
            params={
                "$select": "tender_description,awarded_date,entity",
                "construction": "Y",
                "vendor": vendor,
                "$order": "awarded_date DESC",
                "$limit": limit,
            },
        )
        resp.raise_for_status()
        rows = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise SourceUnavailable(f"Nova Scotia open data request failed: {exc}") from exc
    finally:
        if owns:
            await client.aclose()
    return rows if isinstance(rows, list) else []


# ── Material and equipment suppliers ─────────────────────────────────
# Vendors that sold or rented these things to public bodies. A hit means
# "this vendor was once paid for something described this way", so the
# capability is stored as inferred. The wording is matched narrowly.
SUPPLY_KEYWORDS: dict[tuple[str, str], tuple[str, ...]] = {
    ("material", "concrete"): ("ready mix", "ready-mix", "supply of concrete", "concrete supply"),
    ("material", "steel"): ("rebar", "reinforcing steel", "steel supply", "supply of steel"),
    ("material", "lumber"): ("lumber", "timber", "plywood"),
    ("material", "electrical_supplies"): ("electrical supplies", "wire and cable", "light fixtures", "led fixtures"),
    ("material", "mechanical_equipment"): ("boiler", "chiller", "air handling unit", "rooftop unit", "heat pump"),
    ("material", "windows_doors"): ("supply of windows", "windows and doors", "door hardware", "supply of doors"),
    ("material", "insulation"): ("insulation",),
    ("material", "plumbing_supplies"): ("plumbing supplies", "pipe and fittings", "water heater"),
    ("material", "roofing_materials"): ("roofing material", "shingles", "roofing membrane"),
    ("material", "drywall"): ("drywall", "gypsum"),
    ("equipment", "excavators"): ("excavator",),
    ("equipment", "skid_steers"): ("skid steer", "skid-steer"),
    ("equipment", "cranes"): ("crane rental", "crane service", "mobile crane"),
    ("equipment", "scissor_lifts"): ("scissor lift",),
    ("equipment", "boom_lifts"): ("boom lift", "aerial lift", "man lift"),
    ("equipment", "generators"): ("generator",),
    ("equipment", "compactors"): ("compactor", "roller"),
    ("equipment", "forklifts"): ("forklift", "lift truck"),
    ("equipment", "temporary_site_infrastructure"): ("portable toilet", "temporary fencing", "site trailer", "scaffold"),
}


def aggregate_suppliers(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """One record per vendor whose awards mention a material or equipment keyword."""
    groups: dict[str, list[tuple[dict[str, Any], set[tuple[str, str]]]]] = defaultdict(list)
    skipped: set[str] = set()
    for row in rows:
        text = (row.get("tender_description") or "").lower()
        hits = {key for key, words in SUPPLY_KEYWORDS.items() if any(w in text for w in words)}
        vendor = (row.get("vendor") or "").strip()
        if not hits or not vendor:
            continue
        name = business_name(vendor)
        if name is None or not _key(name):
            skipped.add(vendor.lower())
            continue
        groups[_key(name)].append(({**row, "vendor": name}, hits))

    records = []
    for awards in groups.values():
        name = Counter(a["vendor"].strip() for a, _ in awards).most_common(1)[0][0]
        found = Counter(k for _, hits in awards for k in hits)
        last = max((a.get("awarded_date") or "")[:10] for a, _ in awards)
        records.append({
            "legal_name": name[:500],
            "materials": sorted(slug for (kind, slug) in found if kind == "material"),
            "equipment": sorted(slug for (kind, slug) in found if kind == "equipment"),
            "confidence": "reported",
            "field_confidence": {"materials": "inferred", "equipment": "inferred"},
            "country": None,
            "extra_facts": {"public_supply_awards": len(awards), "last_public_supply_award": last or None},
            "extra_confidence": "verified",
            "sources": [{
                "url": f"{DATASET_URL}?construction=N&vendor={quote(name)}",
                "publisher": f"{PUBLISHER} ({LICENCE_NAME})",
                "snippet": f"{len(awards)} public supply award(s) mentioning construction materials or equipment"[:500],
            }],
        })
    records.sort(key=lambda r: -r["extra_facts"]["public_supply_awards"])
    return records, len(skipped)


async def fetch_suppliers(since_years: int = 5, client: httpx.AsyncClient | None = None) -> tuple[list[dict[str, Any]], int]:
    since = (datetime.now(timezone.utc) - timedelta(days=365 * since_years)).strftime("%Y-%m-%d")
    owns = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT_SECONDS, headers={"User-Agent": "open-data-client/0.2"})
    rows: list[dict[str, Any]] = []
    try:
        offset = 0
        while offset < MAX_ROWS:
            try:
                resp = await client.get(DATASET_URL, params={
                    "$select": "vendor,tender_description,awarded_date,entity",
                    "$where": f"construction='N' AND awarded_date > '{since}'",
                    "$order": ":id", "$limit": PAGE_SIZE, "$offset": offset,
                })
                resp.raise_for_status()
                page = resp.json()
            except (httpx.HTTPError, ValueError) as exc:
                raise SourceUnavailable(f"Nova Scotia open data request failed: {exc}") from exc
            if not isinstance(page, list):
                raise SourceUnavailable(f"Nova Scotia open data error: {str(page)[:200]}")
            rows.extend(page)
            if len(page) < PAGE_SIZE:
                break
            offset += PAGE_SIZE
            await asyncio.sleep(0.5)
    finally:
        if owns:
            await client.aclose()
    return aggregate_suppliers(rows)
