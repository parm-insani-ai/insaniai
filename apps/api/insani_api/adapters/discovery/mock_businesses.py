"""Deterministic mock business-discovery adapter.

Returns the same fictional directory every time. Every record is
explicitly labelled MOCK.
"""

from __future__ import annotations

MOCK_BUSINESSES = [
    {
        "legal_name": "MOCK — Atlantic Electrical Contractors Ltd.",
        "operating_name": "Atlantic Electrical",
        "trades": ["electrical"],
        "website": "https://mock.example/atlantic-electrical",
        "city": "Halifax",
        "province": "Nova Scotia",
        "public_email": "contact@mock.example",
        "confidence": "reported",
        "sources": [{"url": "https://mock.example/cans/atlantic-electrical", "publisher": "CANS (mock)"}],
    },
    {
        "legal_name": "MOCK — Maritime Mechanical Inc.",
        "operating_name": "Maritime Mechanical",
        "trades": ["mechanical", "hvac"],
        "website": "https://mock.example/maritime-mechanical",
        "city": "Dartmouth",
        "province": "Nova Scotia",
        "confidence": "reported",
        "sources": [{"url": "https://mock.example/cans/maritime-mechanical", "publisher": "CANS (mock)"}],
    },
    {
        "legal_name": "MOCK — Halifax Concrete Group",
        "operating_name": "HCG",
        "trades": ["concrete"],
        "website": "https://mock.example/hcg",
        "city": "Halifax",
        "province": "Nova Scotia",
        "confidence": "inferred",
        "sources": [{"url": "https://mock.example/directory/hcg", "publisher": "Mock Directory"}],
    },
    {
        "legal_name": "MOCK — Nova Scotia Steel Fabricators",
        "operating_name": "NSSF",
        "trades": ["structural_steel"],
        "website": "https://mock.example/nssf",
        "city": "Burnside",
        "province": "Nova Scotia",
        "confidence": "verified",
        "sources": [{"url": "https://mock.example/business-registry/nssf", "publisher": "Mock Registry"}],
    },
    {
        "legal_name": "MOCK — Dartmouth Roofing Specialists",
        "operating_name": "DRS",
        "trades": ["roofing"],
        "website": "https://mock.example/drs",
        "city": "Dartmouth",
        "province": "Nova Scotia",
        "confidence": "reported",
        "sources": [{"url": "https://mock.example/directory/drs", "publisher": "Mock Directory"}],
    },
]


async def fetch_businesses(trade: str | None = None) -> list[dict]:
    if not trade:
        return list(MOCK_BUSINESSES)
    return [b for b in MOCK_BUSINESSES if trade in b["trades"]]
