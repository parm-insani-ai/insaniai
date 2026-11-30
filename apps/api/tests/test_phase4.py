"""Phase 4: consent gate, approval gate, message composition, manual send, replies, unsubscribe."""

from types import SimpleNamespace as NS

import pytest
from sqlalchemy import select

from insani_api.core.config import settings
from insani_api.models import AuditLog
from insani_api.services import action_executor, orchestrator, outreach_service
from tests.conftest import make_user
from tests.test_phase2 import _run
from tests.test_phase3 import market  # noqa: F401  (fixture: 1 tower, 3 electrical companies)

SENDER = {"legal_name": "Insani Marketplace Inc.", "mailing_address": "1 Example St, Halifax, NS B3J 0A1",
          "reply_email": "hello@insani-test.com", "phone": "902-555-0199"}
CONSENT = {"basis": "conspicuous_publication", "source_url": "https://veteran.example/contact", "confirmed": True}


@pytest.fixture
async def outreach(client, admin, factory, market, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "anthropic_api_key", "")  # template drafting unless a test says otherwise
    cos, _ = market
    await _run(client, admin, factory, "market_intelligence", {})
    opp = (await client.get("/v1/opportunities?trade=electrical", headers=admin)).json()["items"][0]["id"]
    r = await client.post(f"/v1/companies/{cos['Veteran Electric Ltd']}/contacts", headers=admin,
                          json={"full_name": "General office", "email": "Office@Veteran.example".replace(".example", ".ca")})
    assert r.status_code == 201, r.text
    return NS(opp=opp, cos=cos, contact=r.json()["id"], url=f"/v1/opportunities/{opp}/outreach")


async def _ready(client, admin, o):
    assert (await client.put("/v1/settings/sender-profile", headers=admin, json=SENDER)).json()["complete"] is True
    r = await client.post(f"/v1/contacts/{o.contact}/consent", headers=admin, json=CONSENT)
    assert r.status_code == 200 and r.json()["blocked_reason"] == ""
    r = await client.post(o.url, headers=admin, json={"contact_id": o.contact})
    assert r.status_code == 201, r.text
    return r.json()


async def test_draft_is_refused_without_sender_details_or_consent(client, admin, outreach):
    o = outreach
    contact = (await client.get(f"/v1/companies/{o.cos['Veteran Electric Ltd']}/contacts", headers=admin)).json()[0]
    assert contact["email"] == "office@veteran.ca" and contact["consent_status"] == "none"
    assert contact["blocked_reason"] == "No lawful basis for contact is recorded for this address"

    r = await client.post(o.url, headers=admin, json={"contact_id": o.contact})
    assert r.status_code == 409 and "Sender details are incomplete" in r.json()["detail"]
    await client.put("/v1/settings/sender-profile", headers=admin, json=SENDER)
    r = await client.post(o.url, headers=admin, json={"contact_id": o.contact})
    assert r.status_code == 409 and "No lawful basis" in r.json()["detail"]

    # Recording a basis needs the operator's explicit confirmation and something checkable.
    url = f"/v1/contacts/{o.contact}/consent"
    assert (await client.post(url, headers=admin, json={**CONSENT, "confirmed": False})).status_code == 422
    assert (await client.post(url, headers=admin, json={"basis": "conspicuous_publication", "confirmed": True})).status_code == 409
    assert (await client.post(url, headers=admin, json={"basis": "express", "confirmed": True})).status_code == 409
    assert (await client.post(url, headers=admin, json={"basis": "because", "confirmed": True})).status_code == 422
    ebr = await client.post(url, headers=admin, json={"basis": "existing_business_relationship", "note": "Job in 2025", "confirmed": True})
    assert ebr.json()["consent_expires_at"]  # implied consent of this kind expires
    assert (await client.get("/v1/communications", headers=admin)).json()["total"] == 0  # refusals leave nothing behind
    assert (await client.get("/v1/approvals", headers=admin)).json()["total"] == 0


async def test_draft_composition_and_approval_without_a_provider(client, admin, other_org, factory, outreach):
    o = outreach
    draft = await _ready(client, admin, o)
    assert draft["status"] == "pending_approval" and draft["drafted_by"] == "template" and draft["to_email"] == "office@veteran.ca"
    text = draft["full_text"]
    assert "not a tender or a request for quotation" in text and "has not asked us to contact you" in text
    assert "Insani Marketplace Inc." in text and "1 Example St, Halifax" in text  # CASL: who and where
    assert "/v1/public/unsubscribe?token=" in text
    assert "$" not in text and draft["risk_flags"] == []  # package estimates never leave the system
    assert (await client.post(o.url, headers=admin, json={"contact_id": o.contact})).status_code == 409  # no duplicates

    appr = (await client.get("/v1/approvals?status=pending", headers=admin)).json()["items"][0]
    assert appr["category"] == "communication.email.send" and appr["proposed_action_json"]["body"] == text
    assert appr["supporting_evidence_json"]["consent_basis"] == "conspicuous_publication"

    # Editing keeps the fixed parts and re-checks the wording.
    edit = {"subject": "Invitation to tender", "body": "You have been awarded this. It is worth $2,000,000. Act now."}
    edited = (await client.patch(f"/v1/communications/{draft['id']}", headers=admin, json=edit)).json()
    assert len(edited["risk_flags"]) == 4 and "not a tender or a request for quotation" in edited["full_text"]
    appr = (await client.get("/v1/approvals?status=pending", headers=admin)).json()["items"][0]
    assert appr["risk_flags_json"] == edited["risk_flags"] and "awarded" in appr["proposed_action_json"]["body"]
    await client.patch(f"/v1/communications/{draft['id']}", headers=admin, json={"subject": draft["subject"], "body": draft["body"]})

    # Other organizations and read-only users cannot see or touch it.
    reader = await make_user(client, admin, "r@insani-test.com", "read_only")
    assert (await client.get(f"/v1/communications/{draft['id']}", headers=other_org)).status_code == 404
    assert (await client.post(o.url, headers=reader, json={"contact_id": o.contact})).status_code == 403
    assert (await client.post(f"/v1/approvals/{appr['id']}/approve", headers=reader, json={})).status_code == 403

    # Approving with no provider sends nothing: the message becomes "approved" for manual sending.
    r = await client.post(f"/v1/approvals/{appr['id']}/approve", headers=admin, json={})
    assert r.status_code == 200, r.text
    comm = (await client.get(f"/v1/communications/{draft['id']}", headers=admin)).json()
    assert (comm["status"], comm["sent_method"], comm["sent_at"]) == ("approved", "", None)
    assert (await client.patch(f"/v1/communications/{draft['id']}", headers=admin, json=edit)).status_code == 409  # frozen once approved

    sent = (await client.post(f"/v1/communications/{draft['id']}/mark-sent", headers=admin)).json()
    assert (sent["status"], sent["sent_method"]) == ("sent", "manual") and sent["sent_at"]
    company = (await client.get(f"/v1/companies/{o.cos['Veteran Electric Ltd']}", headers=admin)).json()
    assert company["participation_status"] == "contacted"
    assert (await client.post(f"/v1/communications/{draft['id']}/mark-sent", headers=admin)).status_code == 409

    r = await client.post(f"/v1/communications/{draft['id']}/reply", headers=admin, json={"outcome": "interested", "note": "Call next week"})
    assert r.json()["reply_outcome"] == "interested"
    company = (await client.get(f"/v1/companies/{o.cos['Veteran Electric Ltd']}", headers=admin)).json()
    assert company["participation_status"] == "interested"
    async with factory() as db:
        actions = set((await db.execute(select(AuditLog.action))).scalars())
    assert {"consent.recorded", "approval.approved", "approval.executed", "communication.edited",
            "communication.sent.manual", "communication.reply_recorded"} <= actions


async def test_rejection_sends_nothing_and_is_audited(client, admin, factory, outreach):
    draft = await _ready(client, admin, outreach)
    appr = (await client.get("/v1/approvals?status=pending", headers=admin)).json()["items"][0]
    assert (await client.post(f"/v1/approvals/{appr['id']}/reject", headers=admin, json={"note": "wrong tone"})).status_code == 200
    comm = (await client.get(f"/v1/communications/{draft['id']}", headers=admin)).json()
    assert comm["status"] == "rejected" and comm["sent_at"] is None
    assert (await client.post(f"/v1/communications/{draft['id']}/mark-sent", headers=admin)).status_code == 409
    async with factory() as db:
        actions = list((await db.execute(select(AuditLog.action))).scalars())
    assert "approval.rejected" in actions and not any(a.startswith("communication.sent") for a in actions)


async def test_approved_email_goes_through_the_adapter_with_a_correlation_id(client, admin, outreach, monkeypatch):
    sent = []

    async def provider(payload):
        sent.append(payload)
        return {"external_message_id": "prov-123"}

    draft = await _ready(client, admin, outreach)
    appr = (await client.get("/v1/approvals?status=pending", headers=admin)).json()["items"][0]
    monkeypatch.setitem(action_executor.EMAIL_PROVIDERS, "testmail", provider)
    monkeypatch.setattr(settings, "email_provider", "testmail")
    # A provider alone is not enough: external actions are off by default.
    await client.post(f"/v1/approvals/{appr['id']}/approve", headers=admin, json={})
    assert sent == [] and (await client.get(f"/v1/communications/{draft['id']}", headers=admin)).json()["status"] == "approved"

    # With both switched on, a second message is dispatched by the adapter.
    other = (await client.post(f"/v1/companies/{outreach.cos['Newcomer Electric Inc']}/contacts", headers=admin,
                               json={"full_name": "Office", "email": "info@newcomer.ca"})).json()["id"]
    await client.post(f"/v1/contacts/{other}/consent", headers=admin, json={"basis": "express", "note": "Agreed by phone 28 Nov 2026", "confirmed": True})
    second = (await client.post(outreach.url, headers=admin, json={"contact_id": other})).json()
    appr2 = (await client.get("/v1/approvals?status=pending", headers=admin)).json()["items"][0]
    monkeypatch.setattr(settings, "external_actions_enabled", True)
    assert (await client.post(f"/v1/approvals/{appr2['id']}/approve", headers=admin, json={})).status_code == 200
    assert len(sent) == 1
    assert sent[0]["correlation_id"] == second["id"] and sent[0]["to"] == "info@newcomer.ca"
    assert sent[0]["from"] == "hello@insani-test.com" and "unsubscribe?token=" in sent[0]["body"]
    comm = (await client.get(f"/v1/communications/{second['id']}", headers=admin)).json()
    assert (comm["status"], comm["sent_method"]) == ("sent", "provider")


async def test_suppression_blocks_drafting_approval_and_sending(client, admin, outreach):
    o = outreach
    draft = await _ready(client, admin, o)
    appr = (await client.get("/v1/approvals?status=pending", headers=admin)).json()["items"][0]

    # The recipient uses the unsubscribe link from the message. No login.
    token = draft["full_text"].split("unsubscribe?token=")[1].split()[0]
    page = await client.get(f"/v1/public/unsubscribe?token={token}")
    assert page.status_code == 200 and "Stop these emails" in page.text
    assert (await client.post("/v1/public/unsubscribe", data={"token": token})).status_code == 200
    assert "not valid" in (await client.get("/v1/public/unsubscribe?token=forged")).text
    assert "You are unsubscribed" in (await client.post("/v1/public/unsubscribe", data={"token": "forged"})).text

    contact = (await client.get(f"/v1/companies/{o.cos['Veteran Electric Ltd']}/contacts", headers=admin)).json()[0]
    assert contact["consent_status"] == "suppressed" and "asked not to be contacted" in contact["blocked_reason"]
    # The pending message is withdrawn and can no longer be approved or sent.
    assert (await client.get(f"/v1/communications/{draft['id']}", headers=admin)).json()["status"] == "withdrawn"
    assert (await client.post(f"/v1/approvals/{appr['id']}/approve", headers=admin, json={})).status_code == 409
    # Drafting again is an error, not a draft; and an operator cannot re-grant consent over a suppression.
    r = await client.post(o.url, headers=admin, json={"contact_id": o.contact})
    assert r.status_code == 409 and "asked not to be contacted" in r.json()["detail"]
    assert (await client.post(f"/v1/contacts/{o.contact}/consent", headers=admin, json=CONSENT)).status_code == 409
    assert (await client.get("/v1/communications?status=pending_approval", headers=admin)).json()["total"] == 0


async def test_consent_withdrawn_after_approval_stops_a_manual_send(client, admin, outreach):
    draft = await _ready(client, admin, outreach)
    appr = (await client.get("/v1/approvals?status=pending", headers=admin)).json()["items"][0]
    await client.post(f"/v1/approvals/{appr['id']}/approve", headers=admin, json={})
    await client.patch(f"/v1/companies/{outreach.cos['Veteran Electric Ltd']}", headers=admin, json={"participation_status": "do_not_contact"})
    r = await client.post(f"/v1/communications/{draft['id']}/mark-sent", headers=admin)
    assert r.status_code == 409 and "do not contact" in r.json()["detail"]


async def test_reply_asking_to_unsubscribe_suppresses_the_contact(client, admin, outreach):
    draft = await _ready(client, admin, outreach)
    appr = (await client.get("/v1/approvals?status=pending", headers=admin)).json()["items"][0]
    await client.post(f"/v1/approvals/{appr['id']}/approve", headers=admin, json={})
    await client.post(f"/v1/communications/{draft['id']}/mark-sent", headers=admin)
    assert (await client.post(f"/v1/communications/{draft['id']}/reply", headers=admin, json={"outcome": "maybe"})).status_code == 422
    await client.post(f"/v1/communications/{draft['id']}/reply", headers=admin, json={"outcome": "unsubscribe"})
    contact = (await client.get(f"/v1/companies/{outreach.cos['Veteran Electric Ltd']}/contacts", headers=admin)).json()[0]
    assert contact["consent_status"] == "suppressed"


async def test_agent_drafts_only_for_contacts_with_consent(client, admin, factory, outreach):
    o = outreach
    await client.put("/v1/settings/sender-profile", headers=admin, json=SENDER)
    await client.post(f"/v1/contacts/{o.contact}/consent", headers=admin, json=CONSENT)
    run = await _run(client, admin, factory, "business_development", {"opportunity_id": o.opp})
    assert run["status"] == "succeeded", run
    out = run["outputs_json"]
    assert (out["companies_considered"], out["drafted"], out["skipped"]) == (2, 1, 1)
    assert out["skipped_reasons"] == {"Newcomer Electric Inc": "No contact on record"}
    assert "Nothing has been sent" in out["reminder"]
    assert (await client.get("/v1/approvals?status=pending", headers=admin)).json()["total"] == 1
    assert orchestrator.AGENTS["business_development"].tools == ["outreach_candidates", "draft_outreach"]


async def test_model_draft_is_wrapped_by_fixed_text_and_failure_falls_back_visibly(client, admin, outreach, monkeypatch):
    from insani_api.adapters.llm import outreach_draft

    await client.put("/v1/settings/sender-profile", headers=admin, json=SENDER)
    await client.post(f"/v1/contacts/{outreach.contact}/consent", headers=admin, json=CONSENT)
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key-not-real")
    seen = {}

    async def fake(facts, client=None):
        seen.update(facts)
        return "A project on Wyse Rd", "Hello,\n\nWould you like to hear more? This is a formal invitation to tender.", 0.02

    monkeypatch.setattr(outreach_draft, "draft", fake)
    draft = (await client.post(outreach.url, headers=admin, json={"contact_id": outreach.contact})).json()
    assert draft["drafted_by"] == "model" and draft["risk_flags"] == ["Reads like a formal procurement document"]
    assert "not a tender or a request for quotation" in draft["full_text"] and "unsubscribe?token=" in draft["full_text"]
    assert "estimated" not in str(seen) and not any("value" in k for k in seen)  # no dollar figures reach the model

    async def broken(facts, client=None):
        raise outreach_draft.DraftFailed("Anthropic API error 529")

    monkeypatch.setattr(outreach_draft, "draft", broken)
    other = (await client.post(f"/v1/companies/{outreach.cos['Newcomer Electric Inc']}/contacts", headers=admin,
                               json={"full_name": "Office", "email": "info@newcomer.ca"})).json()["id"]
    await client.post(f"/v1/contacts/{other}/consent", headers=admin, json={"basis": "express", "note": "By phone", "confirmed": True})
    second = (await client.post(outreach.url, headers=admin, json={"contact_id": other})).json()
    assert second["drafted_by"] == "template" and "AI drafting failed" in second["note"]


def test_wording_lint():
    assert outreach_service.lint("Hello", "Would you want to hear about it if the need is confirmed?") == []
    flagged = outreach_service.lint("RFQ", "Sent on behalf of the developer. Guaranteed work, $500,000.")
    assert len(flagged) == 4


async def test_no_dead_unsubscribe_link_when_the_server_is_not_public(client, admin, outreach, monkeypatch):
    monkeypatch.setattr(settings, "api_public_url", "http://localhost:8000")
    draft = await _ready(client, admin, outreach)
    assert "localhost" not in draft["full_text"] and "unsubscribe?token=" not in draft["full_text"]
    assert draft["full_text"].rstrip().endswith('reply with the word "unsubscribe".')
