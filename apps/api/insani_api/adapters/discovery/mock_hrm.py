"""Deterministic mock HRM permit / development discovery adapter.

Returns the same ten fictional developments every time the Development
Discovery Agent is invoked. Every record is explicitly labelled MOCK so
nothing falsely appears as verified live data in the UI.
"""

from __future__ import annotations

from typing import Any

MOCK_DEVELOPMENTS: list[dict[str, Any]] = [
    {
        "name": "MOCK — Robie Place",
        "address": "1234 Robie St, Halifax, NS",
        "latitude": 44.6525,
        "longitude": -63.5900,
        "development_type": "residential",
        "residential_units": 180,
        "floors": 24,
        "estimated_project_value_low": 60_000_000,
        "estimated_project_value_high": 72_000_000,
        "status": "approved",
        "planning_application_status": "approved",
        "building_permit_status": "pending",
        "confidence": "verified",
        "sources": [
            {"url": "https://mock.example/hrm/permits/0001", "publisher": "HRM Open Data (mock)"}
        ],
    },
    {
        "name": "MOCK — Bayers Lake Logistics Hub",
        "address": "150 Chain Lake Dr, Halifax, NS",
        "latitude": 44.6500,
        "longitude": -63.6730,
        "development_type": "industrial",
        "residential_units": None,
        "floors": 1,
        "estimated_project_value_low": 40_000_000,
        "estimated_project_value_high": 55_000_000,
        "status": "permitted",
        "planning_application_status": "approved",
        "building_permit_status": "issued",
        "confidence": "verified",
        "sources": [
            {"url": "https://mock.example/hrm/permits/0002", "publisher": "HRM Open Data (mock)"}
        ],
    },
    {
        "name": "MOCK — Dartmouth Waterfront Residences",
        "address": "77 Alderney Dr, Dartmouth, NS",
        "latitude": 44.6680,
        "longitude": -63.5680,
        "development_type": "mixed_use",
        "residential_units": 240,
        "floors": 18,
        "estimated_project_value_low": 85_000_000,
        "estimated_project_value_high": 100_000_000,
        "status": "under_construction",
        "planning_application_status": "approved",
        "building_permit_status": "issued",
        "confidence": "verified",
        "sources": [
            {"url": "https://mock.example/hrm/permits/0003", "publisher": "HRM Open Data (mock)"}
        ],
    },
    {
        "name": "MOCK — Bedford Park Office Campus",
        "address": "100 Innovation Dr, Bedford, NS",
        "latitude": 44.7325,
        "longitude": -63.6565,
        "development_type": "commercial",
        "residential_units": None,
        "floors": 6,
        "estimated_project_value_low": 25_000_000,
        "estimated_project_value_high": 32_000_000,
        "status": "applied",
        "planning_application_status": "under_review",
        "confidence": "reported",
        "sources": [
            {"url": "https://mock.example/hrm/applications/0004", "publisher": "HRM Planning (mock)"}
        ],
    },
    {
        "name": "MOCK — Spring Garden Mixed-Use",
        "address": "5435 Spring Garden Rd, Halifax, NS",
        "latitude": 44.6420,
        "longitude": -63.5810,
        "development_type": "mixed_use",
        "residential_units": 120,
        "floors": 12,
        "estimated_project_value_low": 45_000_000,
        "estimated_project_value_high": 55_000_000,
        "status": "planned",
        "confidence": "inferred",
        "sources": [
            {"url": "https://mock.example/news/0005", "publisher": "Mock Herald"}
        ],
    },
]


async def fetch_developments(region: str = "hrm", since=None) -> list[dict]:
    """Returns the deterministic mock list. `since` is accepted but ignored."""
    return list(MOCK_DEVELOPMENTS)
