"""Additional live sources: Halifax planning/subdivision/land use, NS tender awards.

Network is replaced throughout; the canned payloads copy the shape of real
responses recorded on 2026-11-27.
"""

import httpx
import pytest

from insani_api.adapters.discovery import arcgis, hrm_permits, hrm_planning, ns_tenders
from insani_api.schemas.agent_io import CompanyRecord, DevelopmentRecord
from insani_api.services import orchestrator
from tests.test_phase2 import FEATURES, _run

PLANNING = {
    "attributes": {
        "APP_NUM": "PLANAPP-2026-03057", "APP_NAME": "Rezoning, LUB Amendment & Development Agreement",
        "APP_TYPE": "Development Agreement Only", "APPSTATUS": "In Review",
        "LOCATION": "112 WYSE RD, DARTMOUTH, NS B3A1M2", "WEBURL": None,
        "PLUSERNAME": "A Planner", "DESCRIPACT": "free text never stored",
    },
    "centroid": {"x": -63.5702, "y": 44.6703},
}
SUBDIVISION = {
    "attributes": {
        "APP_NUM": "SUBDIV-2026-00516", "APP_TYPE": "Preliminary", "APPSTATUS": "Approved",
        "LOCATION": "No primary address specified", "SUBCOMNAME": "BRUNELLO ESTATES",
        "SUBEXISLOT": 1, "SUBPROPLOT": 41, "SUBPRESUNIT": 40,
        "SUBLEGNAME": "PRIVATE OWNER NAME & ANOTHER PERSON",
    },
    "centroid": {"x": -63.7, "y": 44.65},
}
LAND_USE = {
    "attributes": {
        "PERMIT_NUMBER": "GP-2026-01234", "PERMIT_STATUS": "Applicant Revisions", "CIVIC_NUMBER": "7",
        "STREET_NAME": "ALMA CRES", "COMMUNITY": "HALIFAX", "TYPE_OF_STRUCTURE": "Dwelling - Multiple Units",
        "WORK_DESCRIPTION": "free text never stored",
    },
    "geometry": {"x": -63.61, "y": 44.64},
}


def test_planning_subdivision_and_land_use_mapping():
    p = hrm_planning.planning_record(PLANNING)
    s = hrm_planning.subdivision_record(SUBDIVISION)
    u = hrm_planning.land_use_record(LAND_USE)
    for rec in (p, s, u):
        DevelopmentRecord.model_validate(rec)
        assert rec["confidence"] == "verified" and rec["sources"][0]["url"].startswith("https://")
        assert "Open Government Licence" in rec["sources"][0]["publisher"]
    # Nothing personal or free-text leaves the adapter.
    blob = str([p, s, u])
    for forbidden in ("free text", "A Planner", "PRIVATE OWNER", "ANOTHER PERSON"):
        assert forbidden not in blob

    assert p["name"] == "112 Wyse Rd — Development Agreement"
    assert p["address"] == "112 Wyse Rd, Dartmouth, NS"  # postal code removed
    assert (p["status"], p["planning_application_status"]) == ("planned", "In Review")
    assert (p["latitude"], p["longitude"]) == (44.6703, -63.5702)
    assert p["dedupe_key"] == "hrm-planning:planapp-2026-03057"

    assert s["name"] == "Brunello Estates — Subdivision (40 new lots)"
    assert s["address"] is None and s["residential_units"] == 40 and s["status"] == "approved"
    assert u["name"] == "7 Alma Cres — Multiple Units (land use approval)"
    assert (u["status"], u["development_type"]) == ("planned", "residential")

    web = {**PLANNING, "attributes": {**PLANNING["attributes"], "WEBURL": "https://www.halifax.ca/case-1"}}
    assert hrm_planning.planning_record(web)["sources"][0]["url"] == "https://www.halifax.ca/case-1"
    bad = {**PLANNING, "attributes": {**PLANNING["attributes"], "WEBURL": "javascript:alert(1)"}}
    assert hrm_planning.planning_record(bad)["sources"][0]["url"].startswith(hrm_planning.PLANNING_URL)


async def test_planning_query_shape():
    seen = {}

    def handler(request):
        seen.update(dict(request.url.params))
        return httpx.Response(200, json={"features": [PLANNING]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        recs = await hrm_planning.fetch_planning(since_years=3, client=c)
    assert len(recs) == 1 and seen["returnCentroid"] == "true"
    assert "'Cancelled'" in seen["where"] and "Discharge" in seen["where"] and "SUBMITDATE >= DATE" in seen["where"]
    for private_field in ("PLUSERNAME", "DESCRIPACT"):
        assert private_field not in seen["outFields"]

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        await hrm_planning.fetch_subdivisions(min_new_lots=12, client=c)
    assert "SUBPROPLOT - SUBEXISLOT >= 12" in seen["where"] and "SUBLEGNAME" not in seen["outFields"]


async def test_rate_limit_is_retried_then_reported(monkeypatch):
    monkeypatch.setattr(arcgis, "RATE_LIMIT_BACKOFF_SECONDS", (0.0, 0.0))
    limited = {"error": {"code": 429, "message": "Unable to perform query. Too many requests."}}
    replies = [httpx.Response(200, json=limited), httpx.Response(429), httpx.Response(200, json={"features": FEATURES})]

    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: replies.pop(0))) as c:
        assert len(await hrm_permits.fetch_developments(client=c)) == 3
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=limited))) as c:
        with pytest.raises(arcgis.SourceUnavailable, match="rate-limiting"):
            await hrm_permits.fetch_developments(client=c)


# ── Nova Scotia awarded tenders ──────────────────────────────────────
AWARDS = [
    {"vendor": "DEXTER CONSTRUCTION CO. LTD.", "tender_description": "ASPHALT REPAVING, KINGS COUNTY",
     "awarded_amount": "2000000", "awarded_date": "2026-09-01T00:00:00.000", "entity": "Public Works"},
    {"vendor": "DEXTER CONSTRUCTION CO. LTD.", "tender_description": "Culvert replacement",
     "awarded_amount": "500000.50", "awarded_date": "2026-11-03T00:00:00.000", "entity": "Public Works"},
    {"vendor": "Dexter Construction Company Limited", "tender_description": "School paving project",
     "awarded_amount": "100000", "awarded_date": "2025-01-10T00:00:00.000", "entity": "Halifax Regional Municipality"},
    {"vendor": "1st Electric Inc.", "tender_description": "Gym upgrade", "awarded_amount": "0",
     "awarded_date": "2024-05-05T00:00:00.000", "entity": "N.S. Community Colleges"},
    {"vendor": "JAMES CURTIS CRAWFORD", "tender_description": "Snow removal", "awarded_amount": "900",
     "awarded_date": "2024-01-01T00:00:00.000", "entity": "Town"},
    {"vendor": "Jane Doe o/a Doe Roofing", "tender_description": "Roof replacement", "awarded_amount": "40000",
     "awarded_date": "2023-03-03T00:00:00.000", "entity": "Town"},
    {"vendor": "No Bids Received", "tender_description": "x", "awarded_amount": "0",
     "awarded_date": "2023-03-03T00:00:00.000", "entity": "Town"},
    {"vendor": None, "tender_description": "x"},
]


def test_business_name_filter():
    keep = {"ARCP": "ARCP", "Ocean Contractors": "Ocean Contractors", "D&L Engineering": "D&L Engineering",
            "Micah B o/a Paradise Farm": "Paradise Farm", "EllisDon Corporation": "EllisDon Corporation"}
    for vendor, expected in keep.items():
        assert ns_tenders.business_name(vendor) == expected
    for vendor in ("John Smith", "Eric D. Turner", "N/A", "none", "No bids received", "  "):
        assert ns_tenders.business_name(vendor) is None, vendor


def test_award_aggregation():
    records, skipped = ns_tenders.aggregate(AWARDS)
    assert skipped == 2  # the individual and the placeholder; never stored
    assert "CRAWFORD" not in str(records) and "Jane Doe" not in str(records)
    by_name = {r["legal_name"]: r for r in records}
    assert set(by_name) == {"DEXTER CONSTRUCTION CO. LTD.", "1st Electric Inc.", "Doe Roofing"}
    dexter = by_name["DEXTER CONSTRUCTION CO. LTD."]  # three spellings, one company
    CompanyRecord.model_validate(dexter)
    assert dexter["extra_facts"] == {
        "public_construction_awards": 3,
        "public_construction_award_total_cad": "2600000.50",
        "last_public_construction_award": "2026-11-03",
        "awarding_bodies": "Public Works; Halifax Regional Municipality",
    }
    assert set(dexter["trades"]) == {"paving", "general_contracting", "excavation"}
    assert dexter["field_confidence"] == {"trades": "inferred"} and dexter["confidence"] == "reported"
    assert by_name["1st Electric Inc."]["trades"] == ["electrical"]  # from the name; tender text said nothing
    assert by_name["Doe Roofing"]["trades"] == ["roofing"]
    assert ns_tenders.aggregate(AWARDS, min_awards=2)[0] == [dexter]


async def test_award_fetch_pages_and_errors(monkeypatch):
    monkeypatch.setattr(ns_tenders, "PAGE_SIZE", 3)
    offsets = []

    def handler(request):
        q = dict(request.url.params)
        offsets.append(q["$offset"])
        assert "construction='Y'" in q["$where"]
        return httpx.Response(200, json=AWARDS[int(q["$offset"]):int(q["$offset"]) + 3])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        records, skipped = await ns_tenders.fetch_businesses(client=c)
    assert offsets == ["0", "3", "6"] and len(records) == 3 and skipped == 2

    for reply in (httpx.Response(500), httpx.Response(200, json={"error": True, "message": "bad query"})):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: reply)) as c:
            with pytest.raises(arcgis.SourceUnavailable):
                await ns_tenders.fetch_businesses(client=c)


# ── Through the agents ───────────────────────────────────────────────
async def test_business_discovery_from_tender_awards(client, admin, factory, monkeypatch):
    async def fake(since_years=5, min_awards=1, client=None):
        return ns_tenders.aggregate(AWARDS)

    monkeypatch.setattr(ns_tenders, "fetch_businesses", fake)
    run = await _run(client, admin, factory, "discovery_biz", {"source": "ns_tenders"})
    assert run["status"] == "succeeded", run
    out = run["outputs_json"]
    assert (out["data_source"], out["created"], out["skipped"]) == ("ns_tenders", 3, 2)
    assert "private individual" in out["skipped_reason"]

    cos = (await client.get("/v1/companies?q=dexter", headers=admin)).json()["items"]
    assert len(cos) == 1 and cos[0]["participation_status"] == "discovered"
    detail = (await client.get(f"/v1/companies/{cos[0]['id']}", headers=admin)).json()
    assert {"paving", "general_contracting"} <= {c["slug"] for c in detail["capabilities"]}
    ev = (await client.get(f"/v1/evidence?entity_type=company&entity_id={cos[0]['id']}", headers=admin)).json()
    tiers = {e["field_name"]: (e["confidence"], e["extracted_value"]) for e in ev}
    assert tiers["legal_name"][0] == "reported"
    assert tiers["trades"][0] == "inferred"  # guessed from tender wording, and labelled so
    assert tiers["public_construction_awards"] == ("verified", "3")
    assert all(e["source_url"].startswith("https://data.novascotia.ca/") for e in ev)

    ov = (await client.get("/v1/overview", headers=admin)).json()
    assert ov["attributions"] == [{"text": ns_tenders.ATTRIBUTION, "url": ns_tenders.LICENCE_URL}]
    assert ov["has_mock_data"] is False
    again = await _run(client, admin, factory, "discovery_biz", {"source": "ns_tenders"})
    assert again["outputs_json"]["created"] == 0


async def test_all_halifax_sources_in_one_run(client, admin, factory, monkeypatch):
    async def permits(min_value=0, client=None):
        return [hrm_permits.to_record(f) for f in FEATURES]

    async def planning(since_years=5, client=None):
        return [hrm_planning.planning_record(PLANNING)]

    async def subdivisions(since_years=5, min_new_lots=5, client=None):
        assert min_new_lots == 9
        return [hrm_planning.subdivision_record(SUBDIVISION)]

    async def land_use(client=None):
        return [hrm_planning.land_use_record(LAND_USE)]

    monkeypatch.setattr(hrm_permits, "fetch_developments", permits)
    monkeypatch.setattr(hrm_planning, "fetch_planning", planning)
    monkeypatch.setattr(hrm_planning, "fetch_subdivisions", subdivisions)
    monkeypatch.setattr(hrm_planning, "fetch_land_use", land_use)
    monkeypatch.setattr(orchestrator, "SOURCE_PAUSE_SECONDS", 0)

    run = await _run(client, admin, factory, "discovery_dev", {"source": "hrm_all", "min_new_lots": 9})
    assert run["status"] == "succeeded", run
    assert (run["outputs_json"]["created"], run["outputs_json"]["data_source"]) == (6, "hrm_all")
    # The planning file and the two permits at 112 Wyse Rd are offered for linking, not auto-merged.
    dups = (await client.get("/v1/duplicates", headers=admin)).json()["items"]
    assert len(dups) == 3 and {d["reason"] for d in dups} == {"Same address"}
    assert any("Planning application PLANAPP-2026-03057" in d["a"]["detail"] + d["b"]["detail"] for d in dups)
    assert (await client.get("/v1/developments", headers=admin)).json()["total"] == 6


async def test_source_of_the_wrong_kind_fails_the_run(client, admin, factory):
    for agent, source in (("discovery_biz", "hrm_permits"), ("discovery_dev", "ns_tenders")):
        run = await _run(client, admin, factory, agent, {"source": source})
        assert run["status"] == "failed" and "LiveAdapterNotConfigured" in run["error_message"]
    bad = await client.post("/v1/agent-runs", headers=admin, json={"agent": "discovery_dev", "inputs": {"source": "made_up"}})
    assert bad.status_code == 422


def test_company_name_similarity_ignores_generic_words():
    from insani_api.services.ingest_service import company_name_key as key
    from insani_api.services.resolution_service import COMPANY_NAME_SIMILARITY as T, name_similarity as sim

    alike = [("MacLane Holding", "McLane Holdings"), ("Atlantic Coast Roofing", "Atlantic Coast Roofing Services"),
             ("Brilun Construction", "Brilun Contracting Ltd.")]
    different = [("Striker Construction Ltd", "Spicer Construction Ltd."), ("RNS Landscaping", "AMD Landscaping"),
                 ("NOVA CONSTRUCTION CO. LTD.", "NORTHERN CONSTRUCTION INC."), ("XL Electric Limited", "KA Electric Ltd"),
                 ("B. Curry & Sons Construction Ltd.", "Morrison and Sons Construction Ltd.")]
    for a, b in alike:
        assert sim(key(a), key(b)) >= T, (a, b)
    for a, b in different:
        assert sim(key(a), key(b)) < T, (a, b)
