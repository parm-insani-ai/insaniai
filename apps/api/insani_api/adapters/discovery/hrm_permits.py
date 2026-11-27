"""Live development source: Halifax Regional Municipality building permits.

Dataset: "PPL&C Building Permits Geolocated" on the Halifax Open Data hub
(https://data-hrm.hub.arcgis.com), published under the Open Government
Licence – Halifax v1.0, which permits commercial use with attribution and
excludes personal information. The fields read here contain no personal
names. Free-text fields (work description) are deliberately not stored.

Read-only, public, unauthenticated. Requests are sequential and paged.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

LAYER_URL = (
    "https://services2.arcgis.com/11XBiaBYA9Ep0yNJ/arcgis/rest/services/"
    "PPLC_Permits_Geolocated/FeatureServer/0"
)
PUBLISHER = "Halifax Regional Municipality — PPL&C Building Permits"
LICENCE_NAME = "Open Government Licence – Halifax"
LICENCE_URL = "https://data-hrm.hub.arcgis.com/pages/open-data-licence"
ATTRIBUTION = "Contains information licenced under the Open Government Licence—Halifax."

PAGE_SIZE = 500
MAX_RECORDS = 5000
TIMEOUT_SECONDS = 30.0

# Permits that no longer represent a live project are not ingested.
INACTIVE_STATUSES = (
    "Completed", "Expired", "Expired (Closed)", "Withdrawn", "Cancelled", "Refused", "Closed",
)
_STATUS_MAP = {
    "Submitted": "applied",
    "Application Incomplete": "applied",
    "In Review": "applied",
    "Applicant Revisions": "applied",
    "Ready For Issue": "approved",
    "Issued": "permitted",
}
_OUT_FIELDS = (
    "PERMIT_NUMBER,PERMIT_NAME,WORK_TYPE,PERMIT_STATUS,CIVIC_NUMBER,STREET_NAME,COMMUNITY,"
    "ESTIMATED_PROJECT_VALUE,TYPE_OF_STRUCTURE,TOTAL_END_RESIDENTIAL_UNITS,NUMBER_OF_STOREYS,PID"
)
_KEEP_UPPER = {"NS", "NW", "NE", "SW", "SE", "HRM"}


class SourceUnavailable(RuntimeError):
    """The source could not be read. The run fails; nothing is substituted."""


def _title(text: str) -> str:
    return " ".join(w if w in _KEEP_UPPER else w.capitalize() for w in text.split())


def _development_type(structure: str | None) -> str | None:
    s = (structure or "").lower()
    if not s:
        return None
    if s.startswith("mixed use"):
        return "mixed_use"
    if s.startswith("dwelling") or "residential" in s:
        return "residential"
    for key in ("commercial", "industrial", "institutional"):
        if key in s:
            return key
    return s.replace(" - ", " ").replace(" ", "_")[:100]


def _status(permit_status: str) -> str | None:
    if permit_status.startswith("Amendment"):
        return "permitted"  # an amendment only exists for an issued permit
    return _STATUS_MAP.get(permit_status)


def record_url(permit_number: str) -> str:
    where = quote(f"PERMIT_NUMBER='{permit_number}'")
    return f"{LAYER_URL}/query?where={where}&outFields=*&f=html"


def to_record(feature: dict[str, Any]) -> dict[str, Any] | None:
    """Map one ArcGIS feature to DevelopmentRecord input. None if unusable."""
    a = feature.get("attributes") or {}
    permit = (a.get("PERMIT_NUMBER") or "").strip()
    if not permit:
        return None
    street = " ".join(str(a.get(k) or "").strip() for k in ("CIVIC_NUMBER", "STREET_NAME")).strip()
    community = (a.get("COMMUNITY") or "").strip()
    structure = (a.get("TYPE_OF_STRUCTURE") or "").strip()
    address = None
    if street:
        address = _title(street) + (f", {_title(community)}" if community else "") + ", NS"
    if structure.startswith("Mixed Use"):
        label = "Mixed Use"
    else:
        label = structure.split(" - ")[-1] if structure else (a.get("PERMIT_NAME") or "Building permit")
    name = f"{_title(street)} — {label}" if street else f"Permit {permit} — {label}"
    if not street and a.get("PID"):
        name += f" (PID {a['PID']})"

    geometry = feature.get("geometry") or {}
    value = a.get("ESTIMATED_PROJECT_VALUE")
    permit_status = (a.get("PERMIT_STATUS") or "").strip()
    return {
        "name": name[:500],
        "address": address,
        "latitude": geometry.get("y"),
        "longitude": geometry.get("x"),
        "development_type": _development_type(structure),
        "residential_units": a.get("TOTAL_END_RESIDENTIAL_UNITS"),
        "floors": a.get("NUMBER_OF_STOREYS"),
        "estimated_project_value_low": value,
        "estimated_project_value_high": value,
        "status": _status(permit_status),
        "building_permit_status": permit_status or None,
        # The municipality is the permit issuer, so the record is `verified`.
        # The project value is the applicant's own estimate, so `reported`.
        "confidence": "verified",
        "field_confidence": {
            "estimated_project_value_low": "reported",
            "estimated_project_value_high": "reported",
        },
        "dedupe_key": f"hrm-permit:{permit.lower()}",
        "sources": [
            {
                "url": record_url(permit),
                "publisher": f"{PUBLISHER} ({LICENCE_NAME})",
                "snippet": f"Permit {permit}: {a.get('WORK_TYPE') or ''}, status {permit_status}"[:500],
            }
        ],
    }


def _where(min_value: int) -> str:
    inactive = ",".join(f"'{s}'" for s in INACTIVE_STATUSES)
    return (
        f"ESTIMATED_PROJECT_VALUE >= {int(min_value)} "
        "AND WORK_TYPE IN ('New Building','Addition') "
        f"AND PERMIT_STATUS NOT IN ({inactive})"
    )


async def fetch_developments(
    min_value: int = 1_000_000, client: httpx.AsyncClient | None = None
) -> list[dict[str, Any]]:
    """Active new-build and addition permits worth at least `min_value` CAD."""
    owns = client is None
    client = client or httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS, headers={"User-Agent": "insani-api/0.2"}
    )
    records: list[dict[str, Any]] = []
    try:
        offset = 0
        while offset < MAX_RECORDS:
            try:
                resp = await client.get(
                    f"{LAYER_URL}/query",
                    params={
                        "where": _where(min_value),
                        "outFields": _OUT_FIELDS,
                        "orderByFields": "OBJECTID",
                        "resultOffset": offset,
                        "resultRecordCount": PAGE_SIZE,
                        "outSR": 4326,
                        "f": "json",
                    },
                )
                resp.raise_for_status()
                body = resp.json()
            except (httpx.HTTPError, ValueError) as exc:
                raise SourceUnavailable(f"Halifax open data request failed: {exc}") from exc
            if "error" in body:  # ArcGIS reports errors with HTTP 200
                raise SourceUnavailable(f"Halifax open data error: {body['error'].get('message')}")
            features = body.get("features") or []
            records.extend(r for r in map(to_record, features) if r)
            if len(features) < PAGE_SIZE and not body.get("exceededTransferLimit"):
                break
            offset += len(features) or PAGE_SIZE
    finally:
        if owns:
            await client.aclose()
    return records
