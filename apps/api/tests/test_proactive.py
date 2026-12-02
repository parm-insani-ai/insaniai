"""Supplier pages, developer project briefs, the Today list and the autopilot."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from insani_api.adapters.discovery import hrm_permits, ns_tenders
from insani_api.adapters.llm import company_research as cr
from insani_api.core.config import settings
from insani_api.models import Consent
from insani_api.services import orchestrator, portal_service
from tests.conftest import make_user
from tests.test_phase2 import _run
from tests.test_phase3 import market  # noqa: F401
from tests.test_phase4 import SENDER
from tests.test_research import GOOD, FakeClient, response

PORTAL = "/v1/public/portal"


@pytest.fixture
async def ranked(client, admin, factory, market):  # noqa: F811
    cos, devs = market
    await _run(client, admin, factory, "market_intelligence", {})
    opp = (await client.get("/v1/opportunities?trade=electrical", headers=admin)).json()["items"][0]
    return cos, devs, opp


async def _token(client, admin, company_id):
    r = await client.post(f"/v1/companies/{company_id}/portal-link", headers=admin)
    assert r.status_code == 200, r.text
    return r.json()["token"]


async def _rerank(client, admin, factory, opp_id):
    await client.post(f"/v1/opportunities/{opp_id}/match", headers=admin)
    await orchestrator.process_next(factory)
    return (await client.get(f"/v1/opportunities/{opp_id}/detail", headers=admin)).json()["matches"]


async def test_supplier_page_shows_fitting_projects_and_one_click_answers_count(client, admin, other_org, factory, ranked):
    cos, _, opp = ranked
    newcomer, veteran = cos["Newcomer Electric Inc"], cos["Veteran Electric Ltd"]
    assert (await client.post(f"/v1/companies/{newcomer}/portal-link", headers=other_org)).status_code == 404
    assert (await client.post(f"/v1/companies/{cos['Blocked Electric Co']}/portal-link", headers=admin)).status_code == 409
    token = await _token(client, admin, newcomer)
    assert (await client.get(f"{PORTAL}/company?token={'x' * 40}")).status_code == 403
    assert (await client.get(f"{PORTAL}/company?token={await _project_token_for_wrong_use(client, admin, ranked)}")).status_code == 403

    page = (await client.get(f"{PORTAL}/company?token={token}")).json()
    assert page["company"] == "Newcomer Electric Inc" and page["profile_confirmed"] is False
    assert [p["need"] for p in page["projects"]] == ["Electrical"] and page["projects"][0]["name"] == "112 Wyse Rd — Mixed Use"
    assert page["projects"][0]["storeys"] == 22 and page["projects"][0]["your_answer"] == ""
    text = str(page)
    assert "Veteran" not in text and "$" not in text and "estimated" not in text and "6300000" not in text  # no rivals, no money
    yours = {c["name"] for c in page["categories"] if c["yours"]}
    assert "Electrical" in yours

    # Before any answer, the firm with the public track record ranks first.
    assert (await _rerank(client, admin, factory, opp["id"]))[0]["company_name"] == "Veteran Electric Ltd"

    hvac = next(c["id"] for c in page["categories"] if c["name"] == "HVAC" and c["kind"] == "trade")
    electrical = next(c["id"] for c in page["categories"] if c["name"] == "Electrical" and c["kind"] == "trade")
    body = {"token": token, "name": "Nia Newcomer", "interests": {opp["id"]: "interested", "00000000-0000-0000-0000-000000000001": "interested"},
            "category_ids": [electrical, hvac], "email": "Nia@Newcomer.ca", "may_email": True}
    r = await client.post(f"{PORTAL}/company", json=body)
    assert r.status_code == 200 and r.json() == {"recorded": True, "answers": 1, "may_email": True}  # the unknown id is ignored

    co = (await client.get(f"/v1/companies/{newcomer}", headers=admin)).json()
    assert co["participation_status"] == "interested"
    assert sorted(c["slug"] for c in co["capabilities"]) == ["electrical", "hvac"]
    ev = (await client.get(f"/v1/evidence?entity_type=company&entity_id={newcomer}", headers=admin)).json()
    stated = next(e for e in ev if e["confidence"] == "confirmed")
    assert stated["field_name"] == "trades" and stated["extracted_value"] == "electrical, hvac" and "Nia Newcomer" in stated["publisher"]
    contact = (await client.get(f"/v1/companies/{newcomer}/contacts", headers=admin)).json()[0]
    assert (contact["email"], contact["consent_status"], contact["consent_basis"], contact["blocked_reason"]) == ("nia@newcomer.ca", "granted", "express", "")
    assert (await client.get(f"/v1/companies/{newcomer}/interests", headers=admin)).json()[0]["response"] == "interested"
    assert (await client.get(f"{PORTAL}/company?token={token}")).json()["projects"][0]["your_answer"] == "interested"

    # Saying yes puts them first, with the reason shown; the trade is now confirmed, not guessed.
    matches = await _rerank(client, admin, factory, opp["id"])
    assert matches[0]["company_name"] == "Newcomer Electric Inc" and "Said it is interested" in matches[0]["risk_flags"]
    assert matches[0]["features"]["scope"] == 1.0 and float(matches[0]["score"]) < float(matches[1]["score"])

    # "Not for us" takes a company off that shortlist, and a suppressed address is not re-granted by a tick.
    vt = await _token(client, admin, veteran)
    await client.post(f"{PORTAL}/company", json={"token": vt, "name": "Vic Veteran", "interests": {opp["id"]: "not_interested"}})
    assert [m["company_name"] for m in await _rerank(client, admin, factory, opp["id"])] == ["Newcomer Electric Inc"]
    await client.post(f"/v1/contacts/{contact['id']}/suppress", headers=admin, json={})
    again = await client.post(f"{PORTAL}/company", json={**body, "interests": {}})
    assert again.json()["may_email"] is False
    async with factory() as db:
        assert (await db.execute(select(Consent.status))).scalars().all() == ["suppressed"]

    # A do-not-contact company's link stops working.
    await client.patch(f"/v1/companies/{newcomer}", headers=admin, json={"participation_status": "do_not_contact"})
    assert (await client.get(f"{PORTAL}/company?token={token}")).status_code == 403


async def _project_token_for_wrong_use(client, admin, ranked):
    cos, devs, _ = ranked
    buyer = (await client.post("/v1/companies", headers=admin, json={"legal_name": "Wrong Use Developments"})).json()["id"]
    r = await client.post(f"/v1/developments/{devs['112 Wyse Rd — Mixed Use']}/buyer-brief", headers=admin, json={"buyer_company_id": buyer})
    return r.json()["token"]  # a project token must not open a company page


async def test_outreach_points_the_company_at_its_page_only_when_reachable(client, admin, ranked, monkeypatch):
    cos, _, opp = ranked
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    await client.put("/v1/settings/sender-profile", headers=admin, json=SENDER)
    contact = (await client.post(f"/v1/companies/{cos['Veteran Electric Ltd']}/contacts", headers=admin,
                                 json={"full_name": "Office", "email": "office@veteran.ca"})).json()["id"]
    await client.post(f"/v1/contacts/{contact}/consent", headers=admin, json={"basis": "express", "note": "By phone", "confirmed": True})
    draft = (await client.post(f"/v1/opportunities/{opp['id']}/outreach", headers=admin, json={"contact_id": contact})).json()
    assert "https://app.insani-test.com/p/company/" in draft["full_text"] and "no account needed" in draft["full_text"]
    monkeypatch.setattr(settings, "web_public_url", "http://localhost:3000")
    local = (await client.get(f"/v1/communications/{draft['id']}", headers=admin)).json()
    assert "/p/company/" not in local["full_text"] and "localhost" not in local["full_text"]


async def test_project_brief_lets_the_developer_authorize_many_packages_at_once(client, admin, other_org, factory, ranked):
    cos, devs, _ = ranked
    dev = devs["112 Wyse Rd — Mixed Use"]
    buyer = (await client.post("/v1/companies", headers=admin, json={"legal_name": "Harbour Developments Ltd"})).json()["id"]
    link = f"/v1/developments/{dev}/buyer-brief"
    assert (await client.post(link, headers=other_org, json={"buyer_company_id": buyer})).status_code == 404
    assert (await client.post(f"/v1/developments/{devs['9 Elm St — Multiple Units']}/buyer-brief", headers=admin,
                              json={"buyer_company_id": buyer})).status_code == 409  # no opportunities worked out yet
    token = (await client.post(link, headers=admin, json={"buyer_company_id": buyer})).json()["token"]
    state = (await client.get(link, headers=admin)).json()
    assert (state["buyer"], state["packages"], state["answered"]) == ("Harbour Developments Ltd", 17, 0)

    page = (await client.get(f"{PORTAL}/project?token={token}")).json()
    assert page["project"] == {"name": "112 Wyse Rd — Mixed Use", "address": "112 Wyse Rd, Dartmouth, NS", "type": "mixed use",
                               "storeys": 22, "units": 178, "stage": "permitted"}
    by_need = {p["need"]: p for p in page["packages"]}
    assert len(by_need) == 17 and by_need["Electrical"]["firms_available"] == 2 and by_need["Glazing"]["firms_available"] == 0
    text = str(page)
    assert "$" not in text and "Veteran" not in text and "estimated" not in text  # counts only: no names, no money

    answers = {by_need["Electrical"]["opportunity_id"]: "authorized", by_need["Glazing"]["opportunity_id"]: "authorized",
               by_need["Roofing"]["opportunity_id"]: "need_only", by_need["Masonry"]["opportunity_id"]: "not_needed"}
    r = await client.post(f"{PORTAL}/project", json={"token": token, "name": "Dana Buyer", "answers": answers, "note": "Start with these"})
    assert r.json() == {"recorded": 4, "requests_drafted": 2}
    # Answering twice changes nothing: the first answer stands.
    again = await client.post(f"{PORTAL}/project", json={"token": token, "name": "Someone Else", "answers": {k: "not_needed" for k in answers}})
    assert again.json() == {"recorded": 0, "requests_drafted": 0}

    stage = lambda need: client.get(f"/v1/opportunities/{by_need[need]['opportunity_id']}/detail", headers=admin)  # noqa: E731
    e, g, ro, ma, dry = [(await stage(n)).json() for n in ("Electrical", "Glazing", "Roofing", "Masonry", "Drywall")]
    # Electrical was "matched" and glazing only "discovered"; both walk the full path. The request is already drafted.
    assert (e["stage"], g["stage"]) == ("procurement_preparation", "procurement_preparation")
    assert (ro["stage"], ma["stage"], dry["stage"]) == ("demand_verified", "disqualified", "discovered")
    assert e["requirement_tier"] == "confirmed" and ma["requirement_tier"] == "inferred"
    events = (await client.get("/v1/procurement-events", headers=admin)).json()
    assert len(events) == 2 and {x["status"] for x in events} == {"draft"}
    drafted = (await client.get(f"/v1/procurement-events/{events[0]['id']}", headers=admin)).json()
    assert drafted["buyer"] == "Harbour Developments Ltd" and "22 storeys" in drafted["scope_summary"]
    assert "DRAFT PREPARED AUTOMATICALLY" in drafted["scope_summary"]
    assert (await client.get(link, headers=admin)).json()["authorized"] == 2

    # If the operator names a different developer, the old link dies.
    other_buyer = (await client.post("/v1/companies", headers=admin, json={"legal_name": "Different Owner Inc"})).json()["id"]
    await client.post(link, headers=admin, json={"buyer_company_id": other_buyer})
    assert (await client.get(f"{PORTAL}/project?token={token}")).status_code == 403


async def test_today_lists_the_next_actions_in_order(client, admin, other_org, factory, ranked):
    cos, devs, opp = ranked
    kinds = lambda r: [a["kind"] for a in r.json()["actions"]]  # noqa: E731
    first = await client.get("/v1/today", headers=admin)
    assert kinds(first) == ["buyer_brief", "research"]
    brief = first.json()["actions"][0]
    assert "112 Wyse Rd" in brief["title"] and "17 package(s)" in brief["why"] and brief["development_id"] == devs["112 Wyse Rd — Mixed Use"]
    assert len(first.json()["actions"][1]["company_ids"]) == 2  # the two unresearched firms on shortlists
    assert kinds(await client.get("/v1/today", headers=other_org)) == []

    await client.post("/v1/agent-runs", headers=admin, json={"agent": "diagnostic"})
    await orchestrator.process_next(factory)
    assert kinds(await client.get("/v1/today", headers=admin))[0] == "approvals"

    buyer = (await client.post("/v1/companies", headers=admin, json={"legal_name": "Harbour Developments Ltd"})).json()["id"]
    token = (await client.post(f"/v1/developments/{devs['112 Wyse Rd — Mixed Use']}/buyer-brief", headers=admin, json={"buyer_company_id": buyer})).json()["token"]
    await client.post(f"{PORTAL}/project", json={"token": token, "name": "Dana Buyer", "answers": {opp["id"]: "authorized"}})
    after = (await client.get("/v1/today", headers=admin)).json()["actions"]
    assert [a["kind"] for a in after][:2] == ["approvals", "rfq_draft"] and "buyer_brief" not in [a["kind"] for a in after]
    assert "Finish the request" in after[1]["title"] and after[1]["href"].startswith("/procurement/")


async def test_autopilot_does_the_routine_work_and_contacts_nobody(client, admin, factory, monkeypatch):
    from tests.test_phase2 import _feature
    from tests.test_phase3 import AWARDS

    async def permits(min_value=0, client=None):
        return [hrm_permits.to_record(_feature("BP-TOWER", "112", "WYSE RD", 50_000_000, structure="Mixed Use - Residential & Other Use(s)"))]

    async def tenders(since_years=5, min_awards=1, client=None):
        return ns_tenders.aggregate(AWARDS + [{**AWARDS[3], "vendor": "Newcomer Electric Incorporated"}])

    async def no_awards(vendor, limit=30, client=None):
        return []

    monkeypatch.setattr(hrm_permits, "fetch_developments", permits)
    monkeypatch.setattr(ns_tenders, "fetch_businesses", tenders)
    monkeypatch.setattr(ns_tenders, "fetch_awards", no_awards)
    monkeypatch.setattr(settings, "development_source", "hrm_permits")
    monkeypatch.setattr(settings, "business_source", "ns_tenders")
    monkeypatch.setattr(settings, "anthropic_api_key", "")

    reader = await make_user(client, admin, "r@insani-test.com", "read_only")
    cfg = {"enabled": True, "research_dollars_per_day": 1.0, "min_project_value": 10_000_000}
    assert (await client.put("/v1/settings/autopilot", headers=reader, json=cfg)).status_code == 403
    assert (await client.put("/v1/settings/autopilot", headers=admin, json={**cfg, "research_dollars_per_day": 9999})).status_code == 422
    assert (await client.get("/v1/settings/autopilot", headers=admin)).json()["enabled"] is False  # off until switched on
    assert (await client.put("/v1/settings/autopilot", headers=admin, json=cfg)).json() == cfg

    # The worker queues it once a day, not more.
    now = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)
    assert await orchestrator.enqueue_scheduled(factory, now) == 1
    assert await orchestrator.enqueue_scheduled(factory, now.replace(hour=17)) == 0
    assert await orchestrator.process_next(factory) is not None
    run = (await client.get("/v1/agent-runs?agent=autopilot", headers=admin)).json()["items"][0]
    assert run["status"] == "succeeded", run
    out = run["outputs_json"]
    assert (out["new_projects"], out["new_companies"], out["opportunities_created"]) == (1, 3, 17)
    assert out["opportunities_ranked"] == 1 and out["steps_failed"] == {}
    assert out["companies_researched"] == 0  # a budget is set but there is no AI key: nothing is researched, nothing is faked
    assert any("Send the project brief" in t for t in out["top_actions"]) and "Nobody was contacted" in out["reminder"]
    assert (await client.get("/v1/approvals", headers=admin)).json()["total"] == 0
    assert (await client.get("/v1/communications", headers=admin)).json()["total"] == 0

    # With a key and a budget it researches the most-shortlisted unknown firms, inside the budget.
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key-not-real")
    monkeypatch.setattr(cr, "make_client", lambda: FakeClient({"Electric": response(GOOD)}))
    monkeypatch.setattr(orchestrator.AGENTS["research_companies"], "concurrency", 1)
    second = await _run(client, admin, factory, "autopilot", {"research_dollars": 0.60})
    assert second["status"] == "succeeded", second
    assert second["outputs_json"]["companies_researched"] == 2 and second["outputs_json"]["research_dollars"] == pytest.approx(0.54)
    assert second["outputs_json"]["new_projects"] == 0  # nothing duplicated on the second day

    # One broken source is reported and the rest of the work still happens.
    async def down(min_value=0, client=None):
        raise hrm_permits.SourceUnavailable("Halifax open data is rate-limiting requests; try again later")

    monkeypatch.setattr(hrm_permits, "fetch_developments", down)
    third = await _run(client, admin, factory, "autopilot", {"research_dollars": 0})
    assert third["status"] == "succeeded" and "rate-limiting" in third["outputs_json"]["steps_failed"]["projects"]
    assert third["outputs_json"]["opportunities_ranked"] == 2  # research added a second trade to these firms


def test_supplier_and_project_tokens_are_not_interchangeable():
    import uuid

    token = portal_service.make_token("supplier", uuid.uuid4())
    assert portal_service.read_token("supplier", token)["type"] == "supplier"
    with pytest.raises(Exception, match="not valid"):
        portal_service.read_token("project", token)
