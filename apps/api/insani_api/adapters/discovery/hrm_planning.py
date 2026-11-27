"""Live development sources that come before a building permit.

All three are Halifax Open Data layers under the Open Government Licence –
Halifax (same licence and attribution as hrm_permits):

- planning applications  — rezonings, development agreements, site plans
- subdivision applications — new lots being created
- land use approvals      — "development only" permits for new buildings

Not stored: free-text descriptions, the planner's name, and the legal owner
names on subdivision files (those can be individuals).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import httpx

from insani_api.adapters.discovery import arcgis
from insani_api.adapters.discovery.hrm_permits import (
    INACTIVE_STATUSES,
    LICENCE_NAME,
    _development_type,
    title_case,
)

_BASE = "https://services2.arcgis.com/11XBiaBYA9Ep0yNJ/arcgis/rest/services"
PLANNING_URL = f"{_BASE}/PPLC_Planning_Applications_Geolocated/FeatureServer/0"
SUBDIVISION_URL = f"{_BASE}/PPLC_Subdivision_Applications_Geolocated/FeatureServer/0"
LAND_USE_URL = f"{_BASE}/PPLC_Permits_Geolocated/FeatureServer/4"

_POSTAL_CODE = re.compile(r"\s*\b[A-Z]\d[A-Z]\s?\d[A-Z]\d\b", re.I)
_APPROVED = {"Approved", "Recordation"}
_DEAD_APPLICATION = ("Cancelled", "Denied", "Expired", "Withdrawn")


def _address(location: str | None) -> str | None:
    """'790 BEDFORD HWY, BEDFORD, NS B4A1A3' -> '790 Bedford Hwy, Bedford, NS'."""
    text = _POSTAL_CODE.sub("", (location or "").strip())
    if not text or text.lower().startswith("no primary address"):
        return None
    return ", ".join(title_case(part.strip()) for part in text.split(",") if part.strip())


def _since(years: int) -> str:
    day = (datetime.now(timezone.utc) - timedelta(days=365 * years)).strftime("%Y-%m-%d")
    return f"SUBMITDATE >= DATE '{day}'"


def _source(layer_url: str, field: str, number: str, publisher: str, snippet: str, web_url=None):
    url = web_url if isinstance(web_url, str) and web_url.startswith("https://") else (
        f"{layer_url}/query?where={quote(f'{field}=' + chr(39) + number + chr(39))}&outFields=*&f=html"
    )
    return [{"url": url, "publisher": f"Halifax Regional Municipality — {publisher} ({LICENCE_NAME})",
             "snippet": snippet[:500]}]


def _point(feature: dict[str, Any]) -> tuple[float | None, float | None]:
    g = feature.get("centroid") or feature.get("geometry") or {}
    return g.get("y"), g.get("x")


def planning_record(feature: dict[str, Any]) -> dict[str, Any] | None:
    a = feature.get("attributes") or {}
    number = (a.get("APP_NUM") or "").strip()
    if not number:
        return None
    status = (a.get("APPSTATUS") or "").strip()
    kind = (a.get("APP_TYPE") or a.get("APP_NAME") or "Planning application").strip()
    kind = {"Development Agreement Only": "Development Agreement", "All Other Areas": "Site Plan Approval",
            "Downtown Halifax": "Site Plan Approval"}.get(kind, kind)
    address = _address(a.get("LOCATION"))
    lat, lon = _point(feature)
    return {
        "name": f"{address.split(',')[0] if address else 'Application ' + number} — {kind}"[:500],
        "address": address,
        "latitude": lat,
        "longitude": lon,
        "status": "approved" if status in _APPROVED else "planned",
        "planning_application_status": status or None,
        "confidence": "verified",
        "dedupe_key": f"hrm-planning:{number.lower()}",
        "sources": _source(PLANNING_URL, "APP_NUM", number, "PPL&C Planning Applications",
                           f"Planning application {number}: {kind}, status {status}", a.get("WEBURL")),
    }


def subdivision_record(feature: dict[str, Any]) -> dict[str, Any] | None:
    a = feature.get("attributes") or {}
    number = (a.get("APP_NUM") or "").strip()
    if not number:
        return None
    status = (a.get("APPSTATUS") or "").strip()
    new_lots = (a.get("SUBPROPLOT") or 0) - (a.get("SUBEXISLOT") or 0)
    address = _address(a.get("LOCATION"))
    place = (a.get("SUBCOMNAME") or "").strip() or (address.split(",")[0] if address else f"Application {number}")
    lat, lon = _point(feature)
    return {
        "name": f"{title_case(place)} — Subdivision ({new_lots} new lots)"[:500],
        "address": address,
        "latitude": lat,
        "longitude": lon,
        "development_type": "subdivision",
        "residential_units": a.get("SUBPRESUNIT"),
        "status": "approved" if status in _APPROVED else "planned",
        "planning_application_status": f"{a.get('APP_TYPE') or 'Subdivision'}: {status}"[:100],
        "confidence": "verified",
        "dedupe_key": f"hrm-subdivision:{number.lower()}",
        "sources": _source(SUBDIVISION_URL, "APP_NUM", number, "PPL&C Subdivision Applications",
                           f"Subdivision application {number}: {new_lots} new lots, status {status}"),
    }


def land_use_record(feature: dict[str, Any]) -> dict[str, Any] | None:
    a = feature.get("attributes") or {}
    number = (a.get("PERMIT_NUMBER") or "").strip()
    if not number:
        return None
    status = (a.get("PERMIT_STATUS") or "").strip()
    street = " ".join(str(a.get(k) or "").strip() for k in ("CIVIC_NUMBER", "STREET_NAME")).strip()
    community = (a.get("COMMUNITY") or "").strip()
    structure = (a.get("TYPE_OF_STRUCTURE") or "").strip()
    address = (title_case(street) + (f", {title_case(community)}" if community else "") + ", NS") if street else None
    label = "Mixed Use" if structure.startswith("Mixed Use") else (structure.split(" - ")[-1] or "Development")
    lat, lon = _point(feature)
    return {
        "name": f"{title_case(street) if street else 'Approval ' + number} — {label} (land use approval)"[:500],
        "address": address,
        "latitude": lat,
        "longitude": lon,
        "development_type": _development_type(structure),
        "status": "approved" if status == "Issued" or status.startswith("Amendment") else "planned",
        "planning_application_status": f"Land use approval: {status}"[:100],
        "confidence": "verified",
        "dedupe_key": f"hrm-landuse:{number.lower()}",
        "sources": _source(LAND_USE_URL, "PERMIT_NUMBER", number, "PPL&C Land Use Approvals",
                           f"Development only permit {number}: {structure}, status {status}"),
    }


async def fetch_planning(since_years: int = 5, client: httpx.AsyncClient | None = None) -> list[dict]:
    """Rezonings, development agreements and site plan approvals still alive."""
    dead = ",".join(f"'{s}'" for s in _DEAD_APPLICATION)
    where = (
        "APP_NAME IN ('Rezoning, LUB Amendment & Development Agreement','Site Plan Approval') "
        f"AND APPSTATUS NOT IN ({dead}) AND (APPSCOPE IS NULL OR APPSCOPE NOT LIKE '%Discharge%') "
        f"AND {_since(since_years)}"
    )
    fields = "APP_NUM,APP_NAME,APP_TYPE,APPSTATUS,LOCATION,WEBURL"
    features = await arcgis.query_all(PLANNING_URL, where, fields, centroid=True, client=client)
    return [r for r in map(planning_record, features) if r]


async def fetch_subdivisions(
    since_years: int = 5, min_new_lots: int = 5, client: httpx.AsyncClient | None = None
) -> list[dict]:
    """Subdivision applications creating at least `min_new_lots` new lots."""
    dead = ",".join(f"'{s}'" for s in _DEAD_APPLICATION)
    where = (
        f"SUBPROPLOT - SUBEXISLOT >= {int(min_new_lots)} AND APPSTATUS NOT IN ({dead}) "
        f"AND APP_TYPE <> 'Repeal of Final Subdivision' AND {_since(since_years)}"
    )
    fields = "APP_NUM,APP_TYPE,APPSTATUS,LOCATION,SUBCOMNAME,SUBEXISLOT,SUBPROPLOT,SUBPRESUNIT"
    features = await arcgis.query_all(SUBDIVISION_URL, where, fields, centroid=True, client=client)
    return [r for r in map(subdivision_record, features) if r]


async def fetch_land_use(client: httpx.AsyncClient | None = None) -> list[dict]:
    """Active land use approvals for new buildings and additions, excluding houses and sheds."""
    inactive = ",".join(f"'{s}'" for s in INACTIVE_STATUSES)
    where = (
        "PRIMARY_WORK_SCOPE IN ('New Building','Addition') "
        f"AND PERMIT_STATUS NOT IN ({inactive}) "
        "AND TYPE_OF_STRUCTURE NOT IN ('Dwelling - Single Detached','Dwelling - Semi-Detached',"
        "'Accessory Structure','Dwelling - Seasonal')"
    )
    fields = "PERMIT_NUMBER,PERMIT_STATUS,CIVIC_NUMBER,STREET_NAME,COMMUNITY,TYPE_OF_STRUCTURE"
    features = await arcgis.query_all(LAND_USE_URL, where, fields, client=client)
    return [r for r in map(land_use_record, features) if r]
