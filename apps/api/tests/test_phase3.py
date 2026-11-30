"""Phase 3: inferred trade packages, opportunities, ranked matches, weights, bulk merge."""

from datetime import date
from types import SimpleNamespace as NS

import pytest

from insani_api.adapters.discovery import hrm_permits, ns_tenders
from insani_api.services import orchestrator
from insani_api.services.intelligence_service import infer_packages
from insani_api.services.matching_service import DEFAULT_WEIGHTS, CompanyFacts, effective_weights, score
from tests.conftest import make_user
from tests.test_phase2 import _feature, _run

TODAY = date(2026, 11, 30)


# ── Pure rules ───────────────────────────────────────────────────────
def test_package_inference_rules():
    dev = lambda **kw: NS(development_type="residential", floors=None, residential_units=None, status="applied", estimated_project_value_high=None, **kw)  # noqa: E731
    tower = NS(development_type="mixed_use", floors=22, residential_units=178, status="permitted", estimated_project_value_high=50_000_000)
    slugs = [p.slug for p in infer_packages(tower)[0]]
    assert {"concrete", "electrical", "fire_protection", "glazing"} <= set(slugs)
    assert "general_contracting" not in slugs  # permit issued: a builder is normally already in place
    tower.status = "applied"
    assert "general_contracting" in [p.slug for p in infer_packages(tower)[0]]

    low = [p.slug for p in infer_packages(dev())[0]]
    assert "glazing" not in low and "roofing" in low
    sub = infer_packages(NS(development_type="subdivision", floors=None, residential_units=40, status="planned", estimated_project_value_high=None))[0]
    assert {p.slug for p in sub} == {"excavation", "paving", "concrete", "electrical", "landscaping"}
    assert all(p.share is None for p in sub)  # no value basis for a subdivision
    typo = NS(development_type="residential", floors=1, residential_units=1, status="applied", estimated_project_value_high=775_000_000)
    assert infer_packages(typo) == ([], "declared value implausible")
    assert infer_packages(NS(development_type="", floors=3, residential_units=1, status="applied", estimated_project_value_high=None)) == ([], "development type unknown")


def test_score_unknown_never_helps_and_completeness_is_separate():
    known = CompanyFacts(id=None, name="Known", city="Halifax", province="Nova Scotia", awards=99,
                         award_total=99 * 500_000, last_award=date(2026, 6, 1), certifications="COR",
                         trades={"electrical": "reported"})
    thin = CompanyFacts(id=None, name="Thin", trades={"electrical": "verified"})
    w = effective_weights(None)
    s_known, c_known, f_known, _, text = score(known, "electrical", 500_000, w, TODAY)
    s_thin, c_thin, f_thin, missing, _ = score(thin, "electrical", 500_000, w, TODAY)
    assert c_known == 1.0 and f_known["size"] == 1.0 and f_known["geo"] == 1.0
    assert s_known == pytest.approx((30 * .8 + 20 + 20 * 1.0 + 10 + 10 * .8 + 10) / 100)
    assert f_thin == {"scope": 1.0, "geo": None, "experience": None, "size": None, "qualifications": None, "timing": None}
    assert (s_thin, c_thin) == (0.3, 0.3)  # a perfect trade fit alone scores only its own weight
    assert "Office location unknown" in missing and "Bonding, insurance and safety certification unknown" in missing
    assert text.startswith("Trade stated on a company page; based in Halifax")

    # Changing a weight re-ranks without touching code.
    local = CompanyFacts(id=None, name="Local", city="Dartmouth", province="Nova Scotia", trades={"electrical": "inferred"})
    veteran = CompanyFacts(id=None, name="Veteran", province="Ontario", awards=200, trades={"electrical": "inferred"})
    rank = lambda weights: sorted([local, veteran], key=lambda c: -score(c, "electrical", None, weights, TODAY)[0])[0].name  # noqa: E731
    assert rank(effective_weights({"geo": 60, "experience": 5})) == "Local"
    assert rank(effective_weights({"geo": 5, "experience": 60})) == "Veteran"
    assert effective_weights({"geo": -5, "bogus": 50, "scope": "x"}) == {k: float(v) for k, v in DEFAULT_WEIGHTS.items()}


# ── Through the agents and API ───────────────────────────────────────
AWARDS = [
    {"vendor": v, "tender_description": d, "awarded_amount": a, "awarded_date": f"{when}T00:00:00.000", "entity": e}
    for v, d, a, when, e in [
        ("Veteran Electric Ltd", "Electrical upgrade", "900000", "2026-09-01", "Halifax Regional Municipality"),
        ("Veteran Electric Ltd", "Lighting replacement", "700000", "2026-03-01", "Halifax Regional Municipality"),
        ("Veteran Electric Ltd", "Electrical service", "800000", "2025-03-01", "Province of Nova Scotia"),
        ("Newcomer Electric Inc", "Electrical panel", "20000", "2022-02-01", "Town of Truro"),
        ("Blocked Electric Co", "Electrical work", "500000", "2026-10-01", "Halifax Regional Municipality"),
    ]
]


@pytest.fixture
async def market(client, admin, factory, monkeypatch):
    async def permits(min_value=0, client=None):
        return [hrm_permits.to_record(f) for f in (
            _feature("BP-TOWER", "112", "WYSE RD", 50_000_000, structure="Mixed Use - Residential & Other Use(s)"),
            _feature("BP-SMALL", "9", "ELM ST", 1_200_000, units=4, x=-63.6, y=44.6),
        )]

    async def tenders(since_years=5, min_awards=1, client=None):
        return ns_tenders.aggregate(AWARDS)

    monkeypatch.setattr(hrm_permits, "fetch_developments", permits)
    monkeypatch.setattr(ns_tenders, "fetch_businesses", tenders)
    assert (await _run(client, admin, factory, "discovery_dev", {"source": "hrm_permits"}))["status"] == "succeeded"
    assert (await _run(client, admin, factory, "discovery_biz", {"source": "ns_tenders"}))["status"] == "succeeded"
    cos = {c["legal_name"]: c["id"] for c in (await client.get("/v1/companies", headers=admin)).json()["items"]}
    await client.patch(f"/v1/companies/{cos['Blocked Electric Co']}", headers=admin,
                       json={"participation_status": "do_not_contact"})
    devs = {d["name"]: d["id"] for d in (await client.get("/v1/developments", headers=admin)).json()["items"]}
    return cos, devs


async def test_opportunities_are_generated_ranked_and_labelled(client, admin, other_org, factory, market):
    cos, devs = market
    run = await _run(client, admin, factory, "market_intelligence", {})
    assert run["status"] == "succeeded", run
    out = run["outputs_json"]
    # Only the $50M tower passes the default thresholds; its permit is issued, so no general-contracting package.
    assert (out["developments"], out["opportunities_created"]) == (1, 17)
    assert "none is a tender" in out["basis"]

    listing = (await client.get("/v1/opportunities?trade=electrical", headers=admin)).json()
    assert listing["total"] == 1
    row = listing["items"][0]
    assert row["title"] == "Electrical — 112 Wyse Rd — Mixed Use" and row["requirement_tier"] == "inferred"
    assert (row["estimated_value_low"], row["estimated_value_high"]) == ("2700000.00", "6300000.00")  # 9% ± 40%
    assert row["stage"] == "matched" and row["match_count"] == 2 and row["top_match_name"] == "Veteran Electric Ltd"

    detail = (await client.get(f"/v1/opportunities/{row['id']}/detail", headers=admin)).json()
    assert "Inferred, not confirmed by the buyer" in detail["requirement_description"]
    assert "Do not use in external communication" in detail["requirement_description"]
    names = [m["company_name"] for m in detail["matches"]]
    assert names == ["Veteran Electric Ltd", "Newcomer Electric Inc"]  # the do-not-contact firm is never offered
    top, second = detail["matches"]
    assert float(top["score"]) > float(second["score"])
    assert top["features"]["geo"] == 0.7 and second["features"]["geo"] is None  # HRM award vs unknown location
    assert float(top["evidence_completeness"]) == 0.9 and float(second["evidence_completeness"]) == 0.7
    assert "Office location unknown" in second["missing"]
    assert detail["weights"]["scope"] == 30 and "tender_issued" not in detail["allowed_next_stages"]
    assert "pending_verification" in detail["allowed_next_stages"]

    stages = {s["stage"]: s["count"] for s in (await client.get("/v1/opportunity-stages", headers=admin)).json()}
    assert stages["matched"] == 1 and stages["discovered"] == 16  # only electrical has known companies here
    # Trades with no known company stay unranked rather than getting a made-up shortlist.
    glazing = (await client.get("/v1/opportunities?trade=glazing", headers=admin)).json()["items"][0]
    assert glazing["match_count"] == 0 and glazing["stage"] == "discovered"

    market_rows = {r["trade_slug"]: r for r in (await client.get("/v1/market/trades", headers=admin)).json()}
    assert market_rows["electrical"]["opportunities"] == 1 and market_rows["electrical"]["companies"] == 2  # blocked firm excluded
    assert market_rows["glazing"]["opportunities"] == 1 and market_rows["glazing"]["companies"] == 0
    assert market_rows["electrical"]["estimated_value_high"] == "6300000.00"
    assert (await client.get("/v1/market/trades", headers=other_org)).json()[0]["opportunities"] == 0

    # Stages still cannot be skipped, and re-running creates nothing new.
    url = f"/v1/opportunities/{row['id']}/transition"
    assert (await client.post(url, headers=admin, json={"to_stage": "tender_issued"})).status_code == 409
    again = await _run(client, admin, factory, "market_intelligence", {})
    assert again["outputs_json"]["opportunities_created"] == 0 and again["outputs_json"]["already_existed"] == 17

    # Another organization sees none of it.
    assert (await client.get("/v1/opportunities", headers=other_org)).json()["total"] == 0
    assert (await client.get(f"/v1/opportunities/{row['id']}/detail", headers=other_org)).status_code == 404
    assert (await client.post(f"/v1/opportunities/{row['id']}/match", headers=other_org)).status_code == 404
    assert (await client.post(f"/v1/developments/{devs['112 Wyse Rd — Mixed Use']}/opportunities", headers=other_org)).status_code == 404


async def test_changing_weights_reranks_after_rematch(client, admin, factory, market):
    cos, _ = market
    await _run(client, admin, factory, "market_intelligence", {})
    # Give the newcomer a Halifax office so location can decide the ranking.
    await client.patch(f"/v1/companies/{cos['Newcomer Electric Inc']}", headers=admin,
                       json={"city": "Halifax", "province": "Nova Scotia"})
    opp = (await client.get("/v1/opportunities?trade=electrical", headers=admin)).json()["items"][0]["id"]

    async def top():
        r = await client.post(f"/v1/opportunities/{opp}/match", headers=admin)
        assert r.status_code == 202 and await orchestrator.process_next(factory) is not None
        return (await client.get(f"/v1/opportunities/{opp}/detail", headers=admin)).json()["matches"][0]["company_name"]

    assert await top() == "Veteran Electric Ltd"
    reader = await make_user(client, admin, "r@insani-test.com", "read_only")
    body = {"weights": {"geo": 100, "experience": 0, "timing": 0, "size": 0}}
    assert (await client.put("/v1/settings/matching-weights", headers=reader, json=body)).status_code == 403
    for bad in ({"weights": {"geo": 500}}, {"weights": {"charm": 10}},
                {"weights": {k: 0 for k in DEFAULT_WEIGHTS}}):
        assert (await client.put("/v1/settings/matching-weights", headers=admin, json=bad)).status_code == 422
    saved = (await client.put("/v1/settings/matching-weights", headers=admin, json=body)).json()
    assert saved["weights"]["geo"] == 100 and saved["defaults"]["geo"] == 20 and saved["labels"]["geo"] == "Location"
    assert await top() == "Newcomer Electric Inc"
    assert (await client.get("/v1/settings/matching-weights", headers=reader)).json()["weights"]["geo"] == 100


async def test_generate_for_one_development_ignores_thresholds(client, admin, factory, market):
    _, devs = market
    small = devs["9 Elm St — Multiple Units"]
    reader = await make_user(client, admin, "r@insani-test.com", "read_only")
    assert (await client.post(f"/v1/developments/{small}/opportunities", headers=reader)).status_code == 403
    r = await client.post(f"/v1/developments/{small}/opportunities", headers=admin)
    assert r.status_code == 202 and await orchestrator.process_next(factory) is not None
    run = (await client.get(f"/v1/agent-runs/{r.json()['agent_run_id']}", headers=admin)).json()
    # $1.2M and 4 units is under both thresholds, but an explicit request still generates (22 storeys: full list).
    assert run["status"] == "succeeded" and run["outputs_json"]["opportunities_created"] == 17
    listing = (await client.get(f"/v1/opportunities?development_id={small}&order=recent", headers=admin)).json()
    assert listing["total"] == 17 and all(o["development_name"] == "9 Elm St — Multiple Units" for o in listing["items"])


async def test_bulk_merge_of_identical_company_names(client, admin, factory, market):
    rows = [{"legal_name": n} for n in ("PM Spicer Contracting Ltd", "PM Spicer Construction",
                                         "MacLane Holding", "McLane Holdings")]
    await client.post("/v1/companies/import", headers=admin, json={"rows": rows})
    before = (await client.get("/v1/duplicates", headers=admin)).json()
    assert sorted(float(d["score"]) for d in before["items"] if d["entity_type"] == "company") == [0.923, 1.0]
    reader = await make_user(client, admin, "r@insani-test.com", "read_only")
    assert (await client.post("/v1/duplicates/merge-exact", headers=reader)).status_code == 403
    assert (await client.post("/v1/duplicates/merge-exact", headers=admin)).json() == {"merged": 1, "skipped": 0}
    left = (await client.get("/v1/duplicates", headers=admin)).json()["items"]
    assert [d["reason"] for d in left if d["entity_type"] == "company"] == ["Similar name"]  # the 92% pair still asks
    assert (await client.get("/v1/companies?q=spicer", headers=admin)).json()["total"] == 1
    assert (await client.post("/v1/duplicates/merge-exact", headers=admin)).json() == {"merged": 0, "skipped": 0}
