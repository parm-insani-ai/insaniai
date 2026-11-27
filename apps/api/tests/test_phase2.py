"""Phase 2: live permit adapter, company import, entity resolution, users, scheduling."""

from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import func, select

from insani_api.adapters.discovery import arcgis, hrm_permits
from insani_api.core.config import settings
from insani_api.models import AuditLog, Evidence
from insani_api.schemas.agent_io import DevelopmentRecord
from insani_api.services import orchestrator
from insani_api.services.ingest_service import address_key, company_name_key
from tests.conftest import PASSWORD, login, make_user


def _feature(permit, civic, street, value, status="Issued", structure="Dwelling - Multiple Units",
             units=178, x=-63.57, y=44.67, community="DARTMOUTH"):
    # Shape copied from the real service response (2026-11-27).
    return {
        "attributes": {
            "PERMIT_NUMBER": permit, "PERMIT_NAME": "Mixed Use & Commercial Building Permit",
            "WORK_TYPE": "New Building", "PERMIT_STATUS": status, "CIVIC_NUMBER": civic,
            "STREET_NAME": street, "COMMUNITY": community if street else None,
            "ESTIMATED_PROJECT_VALUE": value, "TYPE_OF_STRUCTURE": structure,
            "TOTAL_END_RESIDENTIAL_UNITS": units, "NUMBER_OF_STOREYS": 22, "PID": "00082792",
            "WORK_DESCRIPTION": "free text that must never be stored",
        },
        "geometry": {"x": x, "y": y},
    }


FEATURES = [
    _feature("BPCOM-2025-04375", "112", "WYSE RD", 50_000_000,
             structure="Mixed Use - Residential & Other Use(s)"),
    _feature("BPCOM-2026-00001", "112", "WYSE RD", 4_000_000, status="In Review", x=-63.5701),
    _feature("BPCOM-2026-13888", None, None, 26_000_000, status="Amendment Review", x=-63.60, y=44.70),
]


# ── Pure functions ───────────────────────────────────────────────────
def test_identity_keys():
    assert address_key("6100 Quinpool Road, Halifax, Nova Scotia") == address_key("6100 QUINPOOL RD., Halifax NS")
    assert address_key("6100 Quinpool Rd") != address_key("6102 Quinpool Rd")
    assert address_key(None) == ""
    assert company_name_key("Harbour Electric Ltd.") == company_name_key("HARBOUR ELECTRIC LIMITED")
    assert company_name_key("The A&B Roofing Co. Inc") == "a and b roofing"
    assert company_name_key("Limited Inc") == "limited inc"  # never reduced to nothing


def test_permit_mapping():
    rec = hrm_permits.to_record(FEATURES[0])
    DevelopmentRecord.model_validate(rec)
    assert rec["name"] == "112 Wyse Rd — Mixed Use"
    assert rec["address"] == "112 Wyse Rd, Dartmouth, NS"
    assert (rec["status"], rec["development_type"]) == ("permitted", "mixed_use")
    assert rec["confidence"] == "verified"
    assert rec["field_confidence"]["estimated_project_value_high"] == "reported"
    assert rec["dedupe_key"] == "hrm-permit:bpcom-2025-04375"
    assert rec["sources"][0]["url"].startswith(hrm_permits.LAYER_URL)
    assert "free text" not in str(rec)

    no_address = hrm_permits.to_record(FEATURES[2])
    assert no_address["address"] is None and "BPCOM-2026-13888" in no_address["name"]
    assert no_address["status"] == "permitted"
    assert hrm_permits.to_record({"attributes": {"PERMIT_NUMBER": None}}) is None
    assert hrm_permits.to_record(_feature("X-1", "1", "A ST", 1, status="Brand New Status"))["status"] is None


async def test_permit_fetch_pages_and_filters(monkeypatch):
    monkeypatch.setattr(arcgis, "PAGE_SIZE", 2)
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        q = dict(request.url.params)
        calls.append(q)
        offset = int(q["resultOffset"])
        return httpx.Response(200, json={"features": FEATURES[offset:offset + 2]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        recs = await hrm_permits.fetch_developments(min_value=2_000_000, client=c)
    assert len(recs) == 3 and [c["resultOffset"] for c in calls] == ["0", "2"]
    where = calls[0]["where"]
    assert "ESTIMATED_PROJECT_VALUE >= 2000000" in where and "'Withdrawn'" in where
    assert "WORK_DESCRIPTION" not in calls[0]["outFields"]


@pytest.mark.parametrize(
    "response",
    [httpx.Response(503), httpx.Response(200, json={"error": {"message": "bad"}}),
     httpx.Response(200, text="<html>not json</html>")],
)
async def test_permit_source_errors_are_not_swallowed(response):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: response)) as c:
        with pytest.raises(hrm_permits.SourceUnavailable):
            await hrm_permits.fetch_developments(client=c)


# ── Discovery from the live-source code path (network replaced) ──────
async def _run(client, headers, factory, agent, inputs=None):
    r = await client.post("/v1/agent-runs", headers=headers, json={"agent": agent, "inputs": inputs or {}})
    assert r.status_code == 202, r.text
    assert await orchestrator.process_next(factory) is not None
    return (await client.get(f"/v1/agent-runs/{r.json()['id']}", headers=headers)).json()


@pytest.fixture
def permits(monkeypatch):
    seen = {}

    async def fake(min_value=1_000_000, client=None):
        seen["min_value"] = min_value
        return [hrm_permits.to_record(f) for f in FEATURES]

    monkeypatch.setattr(hrm_permits, "fetch_developments", fake)
    return seen


async def test_permit_discovery_evidence_duplicates_and_attribution(client, admin, factory, permits):
    assert (await client.get("/v1/overview", headers=admin)).json()["attributions"] == []
    run = await _run(client, admin, factory, "discovery_dev", {"source": "hrm_permits", "min_value": 5})
    assert run["status"] == "succeeded", run
    out = run["outputs_json"]
    assert (out["data_source"], out["created"], out["duplicates_flagged"]) == ("hrm_permits", 3, 1)
    assert permits["min_value"] == 5

    devs = (await client.get("/v1/developments?order=value", headers=admin)).json()["items"]
    assert [d["estimated_project_value_high"] for d in devs] == ["50000000.00", "26000000.00", "4000000.00"]
    assert devs[0]["confidence"] == "verified"
    ev = (
        await client.get(f"/v1/evidence?entity_type=development&entity_id={devs[0]['id']}", headers=admin)
    ).json()
    tiers = {e["field_name"]: e["confidence"] for e in ev}
    assert tiers["address"] == "verified" and tiers["estimated_project_value_high"] == "reported"
    assert all("Open Government Licence" in e["publisher"] for e in ev)
    assert (await client.get("/v1/developments?min_value=20000000", headers=admin)).json()["total"] == 2

    ov = (await client.get("/v1/overview", headers=admin)).json()
    assert ov["attributions"] == [{"text": hrm_permits.ATTRIBUTION, "url": hrm_permits.LICENCE_URL}]
    assert ov["pending_duplicates"] == 1 and ov["has_mock_data"] is False

    again = await _run(client, admin, factory, "discovery_dev", {"source": "hrm_permits"})
    assert (again["outputs_json"]["created"], again["outputs_json"]["duplicates_flagged"]) == (0, 0)


async def test_merge_keeps_evidence_and_is_not_undone_by_rediscovery(client, admin, other_org, factory, permits):
    await _run(client, admin, factory, "discovery_dev", {"source": "hrm_permits"})
    dup = (await client.get("/v1/duplicates", headers=admin)).json()["items"][0]
    assert dup["reason"] == "Same address" and dup["entity_type"] == "development"
    big, small = sorted([dup["a"], dup["b"]], key=lambda s: "50,000,000" not in s["detail"])
    url = f"/v1/duplicates/{dup['id']}"

    assert (await client.get("/v1/duplicates", headers=other_org)).json()["total"] == 0
    assert (await client.post(f"{url}/merge", headers=other_org, json={"keep": big["id"]})).status_code == 404
    reader = await make_user(client, admin, "r@insani-test.com", "read_only")
    assert (await client.post(f"{url}/merge", headers=reader, json={"keep": big["id"]})).status_code == 403
    stranger = (await client.get("/v1/developments?q=Permit", headers=admin)).json()["items"][0]["id"]
    assert (await client.post(f"{url}/merge", headers=admin, json={"keep": stranger})).status_code == 409

    assert (await client.post(f"{url}/merge", headers=admin, json={"keep": big["id"]})).status_code == 204
    assert (await client.get(f"/v1/developments/{small['id']}", headers=admin)).status_code == 404
    kept = (await client.get(f"/v1/developments/{big['id']}", headers=admin)).json()
    assert kept["estimated_project_value_high"] == "50000000.00"  # keeper's own value wins
    ev = (
        await client.get(f"/v1/evidence?entity_type=development&entity_id={big['id']}", headers=admin)
    ).json()
    assert len({e["source_url"] for e in ev}) == 2  # both permits now evidence one development
    assert (await client.post(f"{url}/merge", headers=admin, json={"keep": big["id"]})).status_code == 409
    async with factory() as db:
        assert "development.merged" in set((await db.execute(select(AuditLog.action))).scalars())

    # Discovery sees the merged permit again: no new row, keeper not overwritten.
    again = await _run(client, admin, factory, "discovery_dev", {"source": "hrm_permits"})
    assert again["outputs_json"]["created"] == 0 and again["outputs_json"]["duplicates_flagged"] == 0
    assert (await client.get("/v1/developments", headers=admin)).json()["total"] == 2
    kept = (await client.get(f"/v1/developments/{big['id']}", headers=admin)).json()
    assert kept["estimated_project_value_high"] == "50000000.00" and kept["building_permit_status"] == "Issued"


async def test_dismissed_pair_is_not_raised_again(client, admin, factory, permits):
    await _run(client, admin, factory, "discovery_dev", {"source": "hrm_permits"})
    dup = (await client.get("/v1/duplicates", headers=admin)).json()["items"][0]
    assert (await client.post(f"/v1/duplicates/{dup['id']}/dismiss", headers=admin)).status_code == 204
    assert (await client.post(f"/v1/duplicates/{dup['id']}/dismiss", headers=admin)).status_code == 409
    again = await _run(client, admin, factory, "discovery_dev", {"source": "hrm_permits"})
    assert again["outputs_json"]["duplicates_flagged"] == 0
    assert (await client.get("/v1/duplicates", headers=admin)).json()["total"] == 0
    assert (await client.get("/v1/duplicates?status=dismissed", headers=admin)).json()["total"] == 1
    assert (await client.get("/v1/developments", headers=admin)).json()["total"] == 3


# ── Company import ───────────────────────────────────────────────────
ROWS = [
    {"legal_name": "Harbour Electric Limited", "trades": ["Electrical"], "city": "Halifax",
     "public_phone": "902-555-0100"},
    {"legal_name": "Atlantic Coast Roofing", "trades": ["roofing", "Underwater welding"]},
    {"legal_name": "Atlantic Coast Roofing Services", "trades": ["roofing"]},
    {"legal_name": "Bedford Glass", "trades": ["glazing"], "public_phone": "(902) 555-0100"},
]


async def test_company_import_with_source(client, admin):
    body = {"source_url": "https://example.org/members", "publisher": "Example Association", "rows": ROWS}
    r = await client.post("/v1/companies/import", headers=admin, json=body)
    assert r.status_code == 200, r.text
    res = r.json()
    assert (res["created"], res["updated"], res["confidence"]) == (4, 0, "reported")
    assert res["unknown_trades"] == ["Underwater welding"]
    # Similar names, and a shared phone number, are flagged for a person to decide.
    dups = (await client.get("/v1/duplicates", headers=admin)).json()["items"]
    assert sorted(d["reason"] for d in dups) == ["Same phone number", "Similar name"]

    cos = (await client.get("/v1/companies?q=harbour", headers=admin)).json()["items"]
    detail = (await client.get(f"/v1/companies/{cos[0]['id']}", headers=admin)).json()
    assert detail["verification_status"] == "reported" and detail["participation_status"] == "discovered"
    assert [c["slug"] for c in detail["capabilities"]] == ["electrical"]
    ev = (await client.get(f"/v1/evidence?entity_type=company&entity_id={cos[0]['id']}", headers=admin)).json()
    assert ev and {e["source_url"] for e in ev} == {"https://example.org/members"}

    # Same company under a different legal-suffix spelling updates, not duplicates.
    body["rows"] = [{"legal_name": "HARBOUR ELECTRIC LTD.", "website": "https://harbour.example"}]
    res = (await client.post("/v1/companies/import", headers=admin, json=body)).json()
    assert (res["created"], res["updated"]) == (0, 1)
    assert (await client.get("/v1/companies", headers=admin)).json()["total"] == 4
    assert (
        await client.post("/v1/companies", headers=admin, json={"legal_name": "Harbour Electric Inc"})
    ).status_code == 409


async def test_company_import_without_source_is_only_inferred(client, admin, factory):
    r = await client.post("/v1/companies/import", headers=admin, json={"rows": ROWS[:1]})
    assert r.json()["confidence"] == "inferred"
    co = (await client.get("/v1/companies", headers=admin)).json()["items"][0]
    assert co["verification_status"] == "inferred"
    async with factory() as db:
        assert (await db.execute(select(func.count()).select_from(Evidence))).scalar_one() == 0


async def test_company_import_validation_and_roles(client, admin):
    reader = await make_user(client, admin, "r@insani-test.com", "read_only")
    assert (await client.post("/v1/companies/import", headers=reader, json={"rows": ROWS})).status_code == 403
    for bad in ({"rows": []}, {"rows": [{"legal_name": ""}]}, {"source_url": "javascript:alert(1)", "rows": ROWS}):
        assert (await client.post("/v1/companies/import", headers=admin, json=bad)).status_code == 422


async def test_company_merge_with_shared_capability(client, admin):
    await client.post("/v1/companies/import", headers=admin, json={"rows": ROWS[1:3]})
    dup = (await client.get("/v1/duplicates", headers=admin)).json()["items"][0]
    r = await client.post(f"/v1/duplicates/{dup['id']}/merge", headers=admin, json={"keep": dup["a"]["id"]})
    assert r.status_code == 204, r.text
    assert (await client.get("/v1/companies", headers=admin)).json()["total"] == 1
    kept = (await client.get(f"/v1/companies/{dup['a']['id']}", headers=admin)).json()
    assert [c["slug"] for c in kept["capabilities"]] == ["roofing"]
    # Importing the merged-away name again does not bring it back.
    res = (await client.post("/v1/companies/import", headers=admin, json={"rows": ROWS[1:3]})).json()
    assert res["created"] == 0
    assert (await client.get("/v1/companies", headers=admin)).json()["total"] == 1


# ── User management ──────────────────────────────────────────────────
async def test_admin_can_change_role_and_deactivate(client, admin, other_org):
    op = await make_user(client, admin, "op@insani-test.com", "operator")
    users = (await client.get("/v1/users", headers=admin)).json()
    me = next(u for u in users if u["role"] == "admin")
    target = next(u for u in users if u["email"] == "op@insani-test.com")
    url = f"/v1/users/{target['id']}"

    assert (await client.patch(f"/v1/users/{me['id']}", headers=admin, json={"is_active": False})).status_code == 409
    assert (await client.patch(url, headers=op, json={"role": "admin"})).status_code == 403
    assert (await client.patch(url, headers=other_org, json={"role": "admin"})).status_code == 404
    assert (await client.patch(url, headers=admin, json={"role": "wizard"})).status_code == 422

    assert (await client.patch(url, headers=admin, json={"role": "read_only"})).json()["role"] == "read_only"
    assert (await client.post("/v1/developments", headers=op, json={"name": "x"})).status_code == 403

    refresh = (
        await client.post("/v1/auth/login", json={"email": "op@insani-test.com", "password": PASSWORD})
    ).json()["refresh_token"]
    assert (await client.patch(url, headers=admin, json={"is_active": False})).json()["is_active"] is False
    assert (await client.get("/v1/auth/me", headers=op)).status_code == 401
    assert (await client.post("/v1/auth/refresh", json={"refresh_token": refresh})).status_code == 401
    assert (
        await client.post("/v1/auth/login", json={"email": "op@insani-test.com", "password": PASSWORD})
    ).status_code == 401


# ── Scheduled discovery ──────────────────────────────────────────────
async def test_scheduled_discovery(client, admin, other_org, factory, monkeypatch):
    now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    assert await orchestrator.enqueue_scheduled(factory, now) == 0  # off by default
    monkeypatch.setattr(settings, "discovery_interval_hours", 6)
    await client.post("/v1/agents/pause", headers=other_org)
    assert await orchestrator.enqueue_scheduled(factory, now) == 2  # paused org skipped
    assert await orchestrator.enqueue_scheduled(factory, now.replace(hour=13)) == 0  # same interval
    assert await orchestrator.enqueue_scheduled(factory, now.replace(hour=18)) == 2  # next interval
    assert (await client.get("/v1/agent-runs", headers=admin)).json()["total"] == 4
    assert (await client.get("/v1/agent-runs", headers=other_org)).json()["total"] == 0
