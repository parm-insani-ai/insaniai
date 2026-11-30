"""Phase 7: materials and equipment run on the same engine as subcontract trades."""

from types import SimpleNamespace as NS

from insani_api.adapters.discovery import hrm_permits, ns_tenders
from insani_api.services.intelligence_service import infer_packages
from tests.test_phase2 import _feature, _run

SUPPLY_AWARDS = [
    {"vendor": "Maritime Ready Mix Ltd", "tender_description": "Supply of concrete, ready mix, various sites",
     "awarded_date": "2026-05-01T00:00:00.000", "entity": "Public Works"},
    {"vendor": "MARITIME READY MIX LIMITED", "tender_description": "Ready-mix concrete standing offer",
     "awarded_date": "2025-05-01T00:00:00.000", "entity": "Halifax Regional Municipality"},
    {"vendor": "Atlantic Lifting Inc", "tender_description": "Mobile crane and scissor lift rental",
     "awarded_date": "2026-02-01T00:00:00.000", "entity": "Halifax Regional Municipality"},
    {"vendor": "Office Chairs Plus Inc", "tender_description": "Supply of office chairs",
     "awarded_date": "2026-02-01T00:00:00.000", "entity": "Province of Nova Scotia"},
    {"vendor": "Pat Jones", "tender_description": "Generator rental", "awarded_date": "2026-02-01T00:00:00.000", "entity": "Town"},
]


def test_material_and_equipment_packages():
    tower = NS(development_type="mixed_use", floors=22, residential_units=178, status="permitted", estimated_project_value_high=50_000_000)
    by_kind = lambda kinds: {(p.kind, p.slug): p for p in infer_packages(tower, kinds)[0]}  # noqa: E731
    assert all(k == "trade" for k, _ in by_kind(("trade",)))
    mats = by_kind(("material",))
    assert ("material", "concrete") in mats and ("material", "lumber") not in mats and mats[("material", "steel")].share == 4
    kit = by_kind(("equipment",))
    assert ("equipment", "cranes") in kit and all(p.share is None for p in kit.values())  # hire is never priced
    low = NS(development_type="residential", floors=2, residential_units=6, status="applied", estimated_project_value_high=3_000_000)
    low_all = {(p.kind, p.slug) for p in infer_packages(low, ("trade", "material", "equipment"))[0]}
    assert ("material", "lumber") in low_all and ("equipment", "cranes") not in low_all and ("trade", "roofing") in low_all


def test_supplier_aggregation():
    records, skipped = ns_tenders.aggregate_suppliers(SUPPLY_AWARDS)
    assert skipped == 1  # the individual; and the chair vendor is simply not a construction supplier
    by = {r["legal_name"]: r for r in records}
    assert set(by) == {"Maritime Ready Mix Ltd", "Atlantic Lifting Inc"}
    assert by["Maritime Ready Mix Ltd"]["materials"] == ["concrete"] and by["Maritime Ready Mix Ltd"]["extra_facts"]["public_supply_awards"] == 2
    assert by["Atlantic Lifting Inc"]["equipment"] == ["cranes", "scissor_lifts"]
    assert by["Atlantic Lifting Inc"]["field_confidence"] == {"materials": "inferred", "equipment": "inferred"}


async def test_three_marketplaces_one_engine(client, admin, factory, monkeypatch):
    async def permits(min_value=0, client=None):
        return [hrm_permits.to_record(_feature("BP-TOWER", "112", "WYSE RD", 50_000_000, structure="Mixed Use - Residential & Other Use(s)"))]

    async def suppliers(since_years=5, client=None):
        return ns_tenders.aggregate_suppliers(SUPPLY_AWARDS)

    async def contractors(since_years=5, min_awards=1, client=None):
        return ns_tenders.aggregate([{"vendor": "Harbour Concrete Forming Ltd", "tender_description": "Concrete foundation and sidewalk",
                                      "awarded_amount": "400000", "awarded_date": "2026-03-01T00:00:00.000", "entity": "Halifax Regional Municipality"}])

    monkeypatch.setattr(hrm_permits, "fetch_developments", permits)
    monkeypatch.setattr(ns_tenders, "fetch_suppliers", suppliers)
    monkeypatch.setattr(ns_tenders, "fetch_businesses", contractors)
    await _run(client, admin, factory, "discovery_dev", {"source": "hrm_permits"})
    assert (await _run(client, admin, factory, "discovery_biz", {"source": "ns_tenders"}))["status"] == "succeeded"
    run = await _run(client, admin, factory, "discovery_biz", {"source": "ns_supply"})
    assert run["status"] == "succeeded" and (run["outputs_json"]["created"], run["outputs_json"]["skipped"]) == (2, 1)

    mix = (await client.get("/v1/companies?q=ready", headers=admin)).json()["items"][0]
    caps = (await client.get(f"/v1/companies/{mix['id']}", headers=admin)).json()["capabilities"]
    assert [(c["category_type"], c["slug"]) for c in caps] == [("material", "concrete")]
    ev = (await client.get(f"/v1/evidence?entity_type=company&entity_id={mix['id']}", headers=admin)).json()
    assert {e["field_name"]: e["confidence"] for e in ev}["materials"] == "inferred"

    run = await _run(client, admin, factory, "market_intelligence", {"marketplaces": ["trade", "material", "equipment"]})
    out = run["outputs_json"]
    assert run["status"] == "succeeded" and out["opportunities_created"] == 17 + 9 + 8  # trades + materials + equipment incl. crane

    listing = lambda q: client.get(f"/v1/opportunities?limit=200&{q}", headers=admin)  # noqa: E731
    counts = {m: (await listing(f"marketplace={m}")).json()["total"] for m in ("trade", "material", "equipment")}
    assert counts == {"trade": 17, "material": 9, "equipment": 8}
    assert (await listing("")).json()["total"] == 34  # one command centre, one API

    # "Concrete" the trade and "Concrete" the material are different packages with different suppliers.
    concrete = {o["marketplace"]: o for o in (await listing("trade=concrete")).json()["items"]}
    assert concrete["trade"]["top_match_name"] == "Harbour Concrete Forming Ltd"
    assert concrete["material"]["top_match_name"] == "Maritime Ready Mix Ltd"
    assert concrete["material"]["title"].startswith("Concrete (materials)") and concrete["material"]["estimated_value_high"] == "3500000.00"
    crane = (await listing("trade=cranes")).json()["items"][0]
    assert crane["marketplace"] == "equipment" and crane["top_match_name"] == "Atlantic Lifting Inc" and crane["estimated_value_high"] is None
    detail = (await client.get(f"/v1/opportunities/{crane['id']}/detail", headers=admin)).json()
    assert "on hire" in detail["requirement_description"] and "rental periods are not known" in detail["requirement_description"]

    # Same state machine for every marketplace.
    assert crane["stage"] == "matched"
    r = await client.post(f"/v1/opportunities/{crane['id']}/transition", headers=admin, json={"to_stage": "tender_issued"})
    assert r.status_code == 409

    market = (await client.get("/v1/market/trades", headers=admin)).json()
    row = next(m for m in market if (m["marketplace"], m["trade_slug"]) == ("material", "concrete"))
    assert (row["opportunities"], row["companies"]) == (1, 1)
    stages = (await client.get("/v1/opportunity-stages?marketplace=equipment", headers=admin)).json()
    assert sum(s["count"] for s in stages) == 8
