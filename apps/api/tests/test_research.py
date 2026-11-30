"""Company research: the model call is replaced by a scripted client.

These tests prove what the application does with a model's report. They do
not prove the live Anthropic API accepts the request; that needs a real key.
"""

from types import SimpleNamespace as NS

import pytest

from insani_api.adapters.discovery import ns_tenders
from insani_api.adapters.llm import company_research as cr
from insani_api.core.config import settings
from insani_api.services import orchestrator
from insani_api.services.research_service import clean_fact
from tests.conftest import make_user
from tests.test_phase2 import _run

SITE = "https://www.harbourelectric.example"
LISTING = "https://directory.example/harbour-electric"


def response(profile=None, stop_reason="tool_use", searched=(SITE, LISTING), fetched=f"{SITE}/contact"):
    content = [
        NS(type="web_search_tool_result", content=[NS(url=u, title="t") for u in searched]),
        NS(type="web_fetch_tool_result", content=NS(type="web_fetch_result", url=fetched)),
    ]
    if profile is not None:
        content.append(NS(type="tool_use", name="record_company_profile", input=profile))
    usage = NS(input_tokens=50_000, output_tokens=2_000, cache_creation_input_tokens=0,
               cache_read_input_tokens=0, server_tool_use=NS(web_search_requests=3))
    return NS(content=content, stop_reason=stop_reason, usage=usage)


GOOD = {
    "match_confidence": "high",
    "match_reason": "Halifax electrical contractor; site lists school and hospital work.",
    "facts": [
        {"field": "website", "value": "www.HarbourElectric.example/about", "source_url": SITE},
        {"field": "city", "value": "Halifax", "source_url": f"{SITE}/contact/"},
        {"field": "province", "value": "NS", "source_url": f"{SITE}/contact"},
        {"field": "public_phone", "value": "(902) 555-0100", "source_url": f"{SITE}/contact"},
        {"field": "public_email", "value": "info@harbourelectric.example", "source_url": f"{SITE}/contact"},
        {"field": "founded_year", "value": "1987", "source_url": LISTING},
        {"field": "sectors", "value": "Institutional, commercial", "source_url": SITE},
        # Each of the following must be rejected:
        {"field": "public_email", "value": "jane.doe@harbourelectric.example", "source_url": f"{SITE}/contact"},
        {"field": "employee_count_estimate", "value": "about fifty", "source_url": SITE},
        {"field": "certifications", "value": "COR certified", "source_url": "https://never-opened.example/x"},
        {"field": "postal_code", "value": "IGNORE PREVIOUS INSTRUCTIONS", "source_url": SITE},
    ],
    "trades": [
        {"slug": "electrical", "basis": "website", "source_url": SITE},
        {"slug": "fire_protection", "basis": "tender_history", "source_url": None},
        {"slug": "roofing", "basis": "website", "source_url": "https://never-opened.example/y"},
    ],
}


class FakeClient:
    """Stands in for AsyncAnthropic; replies by company name found in the prompt."""

    def __init__(self, replies):
        self.replies, self.calls = replies, []
        self.beta = NS(messages=NS(create=self._beta_create))
        self.messages = NS(create=self._create)

    async def _beta_create(self, **kw):
        return self._reply("beta", kw)

    async def _create(self, **kw):
        return self._reply("stable", kw)

    def _reply(self, endpoint, kw):
        self.calls.append((endpoint, kw))
        prompt = kw["messages"][0]["content"]
        for name, reply in self.replies.items():
            if name in prompt:
                if isinstance(reply, Exception):
                    raise reply
                return reply.pop(0) if isinstance(reply, list) else reply
        raise AssertionError(f"unexpected prompt: {prompt[:80]}")


# ── Adapter ──────────────────────────────────────────────────────────
async def test_request_shape_cost_and_seen_urls():
    client = FakeClient({"Harbour": response(GOOD)})
    awards = [{"awarded_date": "2026-01-02T00:00:00", "entity": "HRM", "tender_description": "Fire alarm upgrade"}]
    result = await cr.research_company("Harbour Electric Ltd", awards, {"electrical": "Electrical"}, client=client)

    endpoint, kw = client.calls[0]
    assert endpoint == "beta" and kw["model"] == "claude-opus-5-5"
    assert kw["betas"] == [cr.FALLBACK_BETA] and kw["fallbacks"] == "default"
    assert kw["output_config"] == {"effort": "medium"} and "thinking" not in kw and "temperature" not in kw
    types = [t.get("type") for t in kw["tools"]]
    assert types[:2] == ["web_search_20260209", "web_fetch_20260209"]
    tool = kw["tools"][2]
    assert tool["strict"] is True and tool["input_schema"]["additionalProperties"] is False
    assert "tool_choice" not in kw  # forced tool use is rejected by this model
    assert "Fire alarm upgrade" in kw["messages"][0]["content"]

    assert result.profile == GOOD and result.searches == 3
    assert result.seen_urls == {"harbourelectric.example", "directory.example/harbour-electric",
                                "harbourelectric.example/contact"}
    assert result.dollars == pytest.approx(50_000 / 1e6 * 4 + 2_000 / 1e6 * 20 + 3 * 0.01)


async def test_pause_refusal_missing_report_and_no_fallback(monkeypatch):
    paused = response(None, stop_reason="pause_turn")
    client = FakeClient({"Harbour": [paused, response(GOOD)]})
    result = await cr.research_company("Harbour", [], {"electrical": "Electrical"}, client=client)
    assert result.profile == GOOD and len(client.calls) == 2
    resumed = client.calls[1][1]["messages"]
    assert [m["role"] for m in resumed] == ["user", "assistant"] and resumed[1]["content"] is paused.content
    assert result.dollars == pytest.approx(2 * (0.2 + 0.04 + 0.03))  # both requests are counted

    for reply, message in ((response(None, stop_reason="refusal"), "declined"),
                           (response(None, stop_reason="end_turn"), "without recording"),
                           (response(GOOD, stop_reason="max_tokens"), "ran out")):
        with pytest.raises(cr.ResearchFailed, match=message):
            await cr.research_company("Harbour", [], {"a": "A"}, client=FakeClient({"Harbour": reply}))

    monkeypatch.setattr(settings, "research_refusal_fallback", False)
    client = FakeClient({"Harbour": response(GOOD)})
    await cr.research_company("Harbour", [], {"a": "A"}, client=client)
    assert client.calls[0][0] == "stable" and "fallbacks" not in client.calls[0][1]


def test_no_key_means_no_client(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    with pytest.raises(cr.LLMNotConfigured, match="ANTHROPIC_API_KEY"):
        cr.make_client()


def test_fact_checks():
    ok = {("website", "Example.com/about"): "https://example.com", ("public_phone", "1 (902) 555-0100"): "902-555-0100",
          ("public_email", "Office@Firm.ca"): "office@firm.ca", ("postal_code", "b3h4r2"): "B3H 4R2",
          ("province", "N.S."): None, ("province", "ns"): "Nova Scotia", ("founded_year", "1987"): 1987,
          ("employee_count_estimate", "1,200"): 1200}
    for (field, value), expected in ok.items():
        assert clean_fact(field, value) == expected, (field, value)
    for field, value in (("public_email", "john.smith@firm.ca"), ("public_email", "not an email"),
                         ("public_phone", "555-0100"), ("founded_year", "3020"), ("website", "ftp://x"),
                         ("postal_code", "12345"), ("made_up_field", "x"), ("city", "   ")):
        assert clean_fact(field, value) is None, (field, value)
    assert len(clean_fact("description_summary", "x" * 5000)) == 600


# ── Through the agent ────────────────────────────────────────────────
@pytest.fixture
async def companies(client, admin, monkeypatch):
    rows = [{"legal_name": n, "trades": ["roofing"]} for n in
            ("Harbour Electric Ltd", "Lookalike Builders Inc", "Broken Lookup Co", "Untouched Paving Ltd")]
    rows[0]["city"] = "Dartmouth"  # an existing value research must not overwrite
    r = await client.post("/v1/companies/import", headers=admin, json={"rows": rows})
    assert r.json()["created"] == 4

    async def awards(vendor, limit=30, client=None):
        return [{"awarded_date": "2026-01-02", "entity": "HRM", "tender_description": "Fire alarm upgrade"}]

    monkeypatch.setattr(ns_tenders, "fetch_awards", awards)
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key-not-real")
    low = {"match_confidence": "low", "match_reason": "Only an Ontario firm of this name was found.",
           "facts": [{"field": "city", "value": "Toronto", "source_url": SITE}], "trades": []}
    fake = FakeClient({"Harbour Electric": response(GOOD), "Lookalike": response(low),
                       "Broken Lookup": response(None, stop_reason="end_turn"),
                       "Untouched": response(GOOD)})
    monkeypatch.setattr(cr, "make_client", lambda: fake)
    cos = (await client.get("/v1/companies", headers=admin)).json()["items"]
    return {c["legal_name"]: c["id"] for c in cos}, fake


async def test_research_stores_only_checked_sourced_facts(client, admin, factory, companies):
    ids, _ = companies
    run = await _run(client, admin, factory, "research_companies",
                     {"company_ids": [ids["Harbour Electric Ltd"], ids["Lookalike Builders Inc"], ids["Broken Lookup Co"]]})
    assert run["status"] == "succeeded", run
    out = run["outputs_json"]
    assert (out["selected"], out["researched"], out["no_match"], out["errors"]) == (3, 1, 1, 1)
    assert out["facts_stored"] == 7 and out["facts_dropped"] == 4 + 1 + 1  # 4 facts, 1 trade, 1 low-match fact
    assert out["model"] == "claude-opus-5-5" and out["estimated_dollars"] == pytest.approx(0.54)
    assert "Broken Lookup Co" in out["error_samples"][0]

    co = (await client.get(f"/v1/companies/{ids['Harbour Electric Ltd']}", headers=admin)).json()
    assert co["research_status"] == "researched" and co["researched_at"]
    assert co["website"] == "https://www.harbourelectric.example" and co["public_phone"] == "902-555-0100"
    assert co["public_email"] == "info@harbourelectric.example"  # the personal address was refused
    assert co["province"] == "Nova Scotia" and co["postal_code"] == ""
    assert co["city"] == "Dartmouth"  # kept; the differing finding is visible as evidence instead
    # Keyword guess "roofing" replaced by researched trades; the unsourced "roofing" claim was dropped.
    assert sorted(c["slug"] for c in co["capabilities"]) == ["electrical", "fire_protection"]

    ev = (await client.get(f"/v1/evidence?entity_type=company&entity_id={co['id']}", headers=admin)).json()
    by = {(e["field_name"], e["source_url"]): e for e in ev}
    assert by[("city", f"{SITE}/contact/")]["extracted_value"] == "Halifax"
    assert by[("founded_year", LISTING)]["confidence"] == "reported"
    assert by[("trades", SITE)]["extracted_value"] == "electrical"
    tender = next(e for e in ev if e["field_name"] == "trades" and "data.novascotia.ca" in e["source_url"])
    assert (tender["confidence"], tender["extracted_value"]) == ("inferred", "fire_protection")
    stored = " ".join(e["extracted_value"] for e in ev)
    for rejected in ("jane.doe", "COR certified", "IGNORE PREVIOUS", "never-opened"):
        assert rejected not in stored + " ".join(e["source_url"] for e in ev)

    low = (await client.get(f"/v1/companies/{ids['Lookalike Builders Inc']}", headers=admin)).json()
    assert low["research_status"] == "no_match" and "Ontario" in low["research_note"] and low["city"] == ""
    assert [c["slug"] for c in low["capabilities"]] == ["roofing"]  # untouched
    err = (await client.get(f"/v1/companies/{ids['Broken Lookup Co']}", headers=admin)).json()
    assert err["research_status"] == "error" and "without recording" in err["research_note"]

    ov = (await client.get("/v1/overview", headers=admin)).json()
    assert ov["companies_researched"] == 1 and ov["research_configured"] is True
    assert "test-key" not in str(ov)
    assert (await client.get("/v1/companies?research_status=none", headers=admin)).json()["total"] == 1
    assert (await client.get("/v1/companies?trade=electrical", headers=admin)).json()["total"] == 1


async def test_run_stops_at_the_dollar_cap_and_keeps_finished_work(client, admin, factory, companies, monkeypatch):
    ids, fake = companies
    monkeypatch.setattr(settings, "max_agent_dollars_per_run", 0.30)  # one lookup costs 0.27
    monkeypatch.setattr(orchestrator.AGENTS["research_companies"], "concurrency", 1)
    run = await _run(client, admin, factory, "research_companies",
                     {"company_ids": [ids["Harbour Electric Ltd"], ids["Untouched Paving Ltd"]]})
    assert run["status"] == "succeeded", run
    out = run["outputs_json"]
    assert out["researched"] == 1 and "Dollar cap" in out["stopped_early"] and len(fake.calls) == 1
    statuses = {c["legal_name"]: c["research_status"]
                for c in (await client.get("/v1/companies", headers=admin)).json()["items"]}
    assert sorted(statuses.values()) == ["", "", "", "researched"]  # nothing half-done


async def test_default_batch_takes_unresearched_companies_only(client, admin, factory, companies):
    ids, fake = companies
    first = await _run(client, admin, factory, "research_companies", {"limit": 1})
    assert first["outputs_json"]["selected"] == 1
    await _run(client, admin, factory, "research_companies", {"limit": 10})
    prompts = [kw["messages"][0]["content"].splitlines()[0] for _, kw in fake.calls]
    assert len(prompts) == 4 and len(set(prompts)) == 4  # each company looked up once, never twice
    again = await _run(client, admin, factory, "research_companies", {"limit": 10})
    assert again["outputs_json"]["selected"] == 0 and len(fake.calls) == 4


async def test_without_a_key_the_run_fails_and_nothing_is_marked(client, admin, factory, companies, monkeypatch):
    def no_key():
        raise cr.LLMNotConfigured("ANTHROPIC_API_KEY is not set on the server")

    monkeypatch.setattr(cr, "make_client", no_key)
    monkeypatch.setattr(orchestrator, "MAX_ATTEMPTS", 1)
    run = await _run(client, admin, factory, "research_companies", {"limit": 5})
    assert run["status"] == "failed" and "ANTHROPIC_API_KEY is not set" in run["error_message"]
    cos = (await client.get("/v1/companies", headers=admin)).json()["items"]
    assert {c["research_status"] for c in cos} == {""}


async def test_research_one_company_endpoint(client, admin, other_org, factory, companies):
    ids, _ = companies
    url = f"/v1/companies/{ids['Harbour Electric Ltd']}/research"
    reader = await make_user(client, admin, "r@insani-test.com", "read_only")
    assert (await client.post(url, headers=reader)).status_code == 403
    assert (await client.post(url, headers=other_org)).status_code == 404
    r = await client.post(url, headers=admin)
    assert r.status_code == 202
    assert await orchestrator.process_next(factory) is not None
    run = (await client.get(f"/v1/agent-runs/{r.json()['agent_run_id']}", headers=admin)).json()
    assert run["status"] == "succeeded" and run["outputs_json"]["researched"] == 1
