"""Account security, research spend control, SMTP sending, buyer confirmation, attachments."""

import itertools
import socket
from datetime import datetime, timedelta, timezone

import pytest
from aiosmtpd.controller import Controller
from sqlalchemy import select

from insani_api.adapters.llm import company_research as cr
from insani_api.core.config import settings
from insani_api.models import AuditLog
from insani_api.services import orchestrator
from tests.conftest import PASSWORD, make_user
from tests.test_phase2 import _run
from tests.test_phase4 import CONSENT, SENDER, outreach  # noqa: F401
from tests.test_phase3 import market  # noqa: F401
from tests.test_phase5 import PUB, SCOPE, _bid, _issued, _past_deadline, _stage, rfq  # noqa: F401
from tests.test_research import GOOD, FakeClient, response

PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF"


# ── Account security ────────────────────────────────────────────────
async def test_lockout_password_change_and_admin_reset(client, admin, other_org, factory):
    op = await make_user(client, admin, "op@insani-test.com", "operator")
    login = lambda pw: client.post("/v1/auth/login", json={"email": "op@insani-test.com", "password": pw})  # noqa: E731
    for _ in range(settings.login_max_failures):
        assert (await login("wrong-password-123")).status_code == 401
    assert (await login(PASSWORD)).status_code == 401  # locked: even the right password is refused
    async with factory() as db:
        assert "user.locked" in set((await db.execute(select(AuditLog.action))).scalars())

    users = (await client.get("/v1/users", headers=admin)).json()
    target = next(u["id"] for u in users if u["email"] == "op@insani-test.com")
    reset = f"/v1/users/{target}/reset-password"
    assert (await client.post(reset, headers=op, json={"new_password": "another-password-1"})).status_code == 403
    assert (await client.post(reset, headers=other_org, json={"new_password": "another-password-1"})).status_code == 404
    assert (await client.post(reset, headers=admin, json={"new_password": "short"})).status_code == 422
    assert (await client.post(reset, headers=admin, json={"new_password": "another-password-1"})).status_code == 204
    assert (await login(PASSWORD)).status_code == 401
    session = (await login("another-password-1")).json()  # unlocked by the reset
    headers = {"Authorization": f"Bearer {session['access_token']}"}

    change = "/v1/auth/change-password"
    bad = await client.post(change, headers=headers, json={"current_password": "not-it-at-all-1", "new_password": "third-password-123"})
    assert bad.status_code == 403
    ok = await client.post(change, headers=headers, json={"current_password": "another-password-1", "new_password": "third-password-123"})
    assert ok.status_code == 204
    assert (await client.post("/v1/auth/refresh", json={"refresh_token": session["refresh_token"]})).status_code == 401
    assert (await login("third-password-123")).status_code == 200
    # A failed attempt count resets on success, so occasional typos never add up to a lockout.
    for _ in range(settings.login_max_failures - 1):
        await login("wrong-password-123")
    assert (await login("third-password-123")).status_code == 200
    for _ in range(settings.login_max_failures - 1):
        await login("wrong-password-123")
    assert (await login("third-password-123")).status_code == 200


# ── Research spend control ──────────────────────────────────────────
async def test_research_run_can_be_given_a_larger_budget_up_to_the_ceiling(client, admin, factory, monkeypatch):
    names = [f"Budget Test Co {i} Ltd" for i in range(6)]
    await client.post("/v1/companies/import", headers=admin, json={"rows": [{"legal_name": n} for n in names]})

    async def no_awards(vendor, limit=30, client=None):
        return []

    from insani_api.adapters.discovery import ns_tenders
    monkeypatch.setattr(ns_tenders, "fetch_awards", no_awards)
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key-not-real")
    monkeypatch.setattr(cr, "make_client", lambda: FakeClient({"Budget Test": response(GOOD)}))
    monkeypatch.setattr(orchestrator.AGENTS["research_companies"], "concurrency", 1)
    monkeypatch.setattr(settings, "max_agent_dollars_per_run", 0.30)  # default cap: one lookup (0.27 each)
    first = await _run(client, admin, factory, "research_companies", {"limit": 6})
    assert first["outputs_json"]["researched"] == 1
    monkeypatch.setattr(settings, "research_max_dollars_per_run", 0.90)  # server ceiling: three lookups
    asked = await _run(client, admin, factory, "research_companies", {"limit": 6, "max_dollars": 500})
    assert asked["outputs_json"]["researched"] == 3 and "$0.90" in asked["outputs_json"]["stopped_early"]
    bad = await client.post("/v1/agent-runs", headers=admin, json={"agent": "research_companies", "inputs": {"max_dollars": -1}})
    assert bad.status_code == 422


# ── Real SMTP delivery, to a mail server running inside the test ─────
class _Inbox:
    def __init__(self):
        self.messages = []

    async def handle_DATA(self, server, session, envelope):
        self.messages.append(envelope)
        return "250 OK"


@pytest.fixture
def mail_server(monkeypatch):
    inbox = _Inbox()
    with socket.socket() as probe:  # find a free port for the test mail server
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    controller = Controller(inbox, hostname="127.0.0.1", port=port)
    controller.start()
    monkeypatch.setattr(settings, "email_provider", "smtp")
    monkeypatch.setattr(settings, "smtp_host", "127.0.0.1")
    monkeypatch.setattr(settings, "smtp_port", port)
    monkeypatch.setattr(settings, "smtp_starttls", False)
    yield inbox
    controller.stop()


async def _pending_message(client, admin, o):
    await client.put("/v1/settings/sender-profile", headers=admin, json=SENDER)
    await client.post(f"/v1/contacts/{o.contact}/consent", headers=admin, json=CONSENT)
    draft = (await client.post(o.url, headers=admin, json={"contact_id": o.contact})).json()
    appr = (await client.get("/v1/approvals?status=pending", headers=admin)).json()["items"][0]["id"]
    return draft, appr


async def test_smtp_sends_only_when_enabled_and_reports_failure_honestly(client, admin, outreach, mail_server, monkeypatch):  # noqa: F811
    draft, appr = await _pending_message(client, admin, outreach)

    # Provider configured, but external actions still off: approved, nothing delivered.
    assert (await client.post(f"/v1/approvals/{appr}/approve", headers=admin, json={})).status_code == 200
    assert mail_server.messages == []
    assert (await client.get(f"/v1/communications/{draft['id']}", headers=admin)).json()["status"] == "approved"

    # Second message, with external actions on: delivered through SMTP.
    other = (await client.post(f"/v1/companies/{outreach.cos['Newcomer Electric Inc']}/contacts", headers=admin,
                               json={"full_name": "Office", "email": "info@newcomer.ca"})).json()["id"]
    await client.post(f"/v1/contacts/{other}/consent", headers=admin, json={"basis": "express", "note": "By phone", "confirmed": True})
    second = (await client.post(outreach.url, headers=admin, json={"contact_id": other})).json()
    appr2 = (await client.get("/v1/approvals?status=pending", headers=admin)).json()["items"][0]["id"]
    monkeypatch.setattr(settings, "external_actions_enabled", True)

    # The mail server is unreachable: the approval fails, and nothing is recorded as sent.
    good_port = settings.smtp_port
    monkeypatch.setattr(settings, "smtp_port", 1)
    r = await client.post(f"/v1/approvals/{appr2}/approve", headers=admin, json={})
    assert r.status_code == 409 and "could not be sent" in r.json()["detail"]
    state = (await client.get(f"/v1/communications/{second['id']}", headers=admin)).json()
    assert (state["status"], state["sent_at"]) == ("pending_approval", None)
    assert (await client.get("/v1/approvals?status=pending", headers=admin)).json()["total"] == 1

    monkeypatch.setattr(settings, "smtp_port", good_port)
    assert (await client.post(f"/v1/approvals/{appr2}/approve", headers=admin, json={})).status_code == 200
    assert len(mail_server.messages) == 1
    env = mail_server.messages[0]
    raw = env.content.decode()
    assert env.rcpt_tos == ["info@newcomer.ca"] and env.mail_from == "hello@insani-test.com"
    assert f"X-Mardana-Correlation-Id: {second['id']}" in raw and "not a tender" in raw and "unsubscribe" in raw
    sent = (await client.get(f"/v1/communications/{second['id']}", headers=admin)).json()
    assert (sent["status"], sent["sent_method"]) == ("sent", "provider")


async def test_smtp_refuses_to_send_a_password_without_encryption(monkeypatch):
    from insani_api.adapters.communication import smtp_email

    monkeypatch.setattr(settings, "smtp_host", "127.0.0.1")
    monkeypatch.setattr(settings, "smtp_username", "user")
    monkeypatch.setattr(settings, "smtp_starttls", False)
    with pytest.raises(smtp_email.EmailNotConfigured, match="unencrypted"):
        await smtp_email.send({"to": "a@b.ca", "subject": "s", "body": "b"})
    monkeypatch.setattr(settings, "smtp_host", "")
    with pytest.raises(smtp_email.EmailNotConfigured, match="SMTP_HOST"):
        await smtp_email.send({"to": "a@b.ca", "subject": "s", "body": "b"})


# ── The buyer's own confirmation ────────────────────────────────────
_street = itertools.count(9)


async def _buyer_ready(client, admin, o):
    """An opportunity at 'matched' with a buyer named (the rfq fixture leaves it at demand_verified)."""
    dev = (await client.post("/v1/developments", headers=admin, json={"name": "Second Tower", "address": f"{next(_street)} Queen St"})).json()
    opp = (await client.post("/v1/opportunities", headers=admin, json={
        "development_id": dev["id"], "category_slug": "roofing", "title": "Roofing — Second Tower"})).json()["id"]
    for s in ("researched", "matched"):
        await client.post(f"/v1/opportunities/{opp}/transition", headers=admin, json={"to_stage": s})
    return opp


async def test_buyer_confirms_the_need_on_their_own_page(client, admin, other_org, factory, rfq):  # noqa: F811
    opp = await _buyer_ready(client, admin, rfq)
    link = f"/v1/opportunities/{opp}/buyer-confirmation-link"
    assert "Set the buyer" in (await client.post(link, headers=admin)).json()["detail"]
    await client.put(f"/v1/opportunities/{opp}/buyer", headers=admin, json={"company_id": rfq.cos["Harbour Developments Ltd"]})
    assert (await client.post(link, headers=other_org)).status_code == 404
    first = (await client.post(link, headers=admin)).json()["buyer_token"]
    assert await _stage(client, admin, opp) == "buyer_contacted"
    token = (await client.post(link, headers=admin)).json()["buyer_token"]  # a new link cancels the old one
    assert (await client.get(f"{PUB}/confirm?token={first}")).status_code == 403
    assert (await client.get(f"{PUB}/confirm?token={'z' * 43}")).status_code == 403

    page = (await client.get(f"{PUB}/confirm?token={token}")).json()
    assert (page["project_name"], page["category"], page["response"]) == ("Second Tower", "Roofing", "")
    assert set(page["choices"]) == {"authorized", "need_only", "not_needed"} and "estimated" not in str(page)
    assert (await client.post(f"{PUB}/confirm", json={"token": token, "name": "Dana Buyer", "response": "maybe"})).status_code == 422

    a1 = (await client.post(f"{PUB}/confirm", json={"token": token, "name": "Dana Buyer", "response": "authorized", "note": "Go ahead"})).json()
    a2 = (await client.post(f"{PUB}/confirm", json={"token": token, "name": "Someone Else", "response": "not_needed"})).json()
    assert (a1["already_answered"], a2["already_answered"], a2["response"]) == (False, True, "authorized")  # first answer stands

    assert await _stage(client, admin, opp) == "buyer_authorization_obtained"
    state = (await client.get(f"/v1/opportunities/{opp}/buyer", headers=admin)).json()
    assert (state["response"], state["responder"], state["note"]) == ("authorized", "Dana Buyer", "Go ahead")
    detail = (await client.get(f"/v1/opportunities/{opp}/detail", headers=admin)).json()
    assert detail["requirement_tier"] == "confirmed" and detail["confidence"] == "confirmed"  # no longer an inference
    assert (await client.post(link, headers=admin)).status_code == 409  # already answered
    # The request for quotes can now start with no manual stage moves.
    assert (await client.post(f"/v1/opportunities/{opp}/procurement-event", headers=admin)).status_code == 201

    # "Need it, don't collect quotes" stops one step earlier; "no" closes the opportunity.
    for answer, stage, tier in (("need_only", "demand_verified", "confirmed"), ("not_needed", "disqualified", "inferred")):
        other = await _buyer_ready(client, admin, rfq)
        await client.put(f"/v1/opportunities/{other}/buyer", headers=admin, json={"company_id": rfq.cos["Harbour Developments Ltd"]})
        t = (await client.post(f"/v1/opportunities/{other}/buyer-confirmation-link", headers=admin)).json()["buyer_token"]
        await client.post(f"{PUB}/confirm", json={"token": t, "name": "Dana Buyer", "response": answer})
        d = (await client.get(f"/v1/opportunities/{other}/detail", headers=admin)).json()
        assert (d["stage"], d["requirement_tier"]) == (stage, tier)


# ── Attachments ─────────────────────────────────────────────────────
async def test_request_and_bid_files(client, admin, other_org, factory, rfq, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    o = rfq
    await o.advance("buyer_authorization_obtained")
    await client.put(f"/v1/opportunities/{o.opp}/buyer", headers=admin, json={"company_id": o.cos["Harbour Developments Ltd"]})
    eid = (await client.post(f"/v1/opportunities/{o.opp}/procurement-event", headers=admin)).json()["id"]
    base = f"/v1/procurement-events/{eid}"
    up = lambda name, data, headers=admin: client.post(f"{base}/attachments", headers=headers, files={"file": (name, data)})  # noqa: E731

    assert (await up("malware.exe", b"MZ...")).status_code == 422                 # type not allowed
    assert (await up("drawing.pdf", b"MZ this is not a pdf")).status_code == 422    # contents do not match the name
    assert (await up("empty.pdf", b"")).status_code == 422
    monkeypatch.setattr(settings, "max_upload_mb", 0)
    assert (await up("big.pdf", PDF)).status_code == 413
    monkeypatch.setattr(settings, "max_upload_mb", 15)
    ok = await up("../../etc/Drawings A-101.pdf", PDF)
    assert ok.status_code == 200
    spec = ok.json()["attachments"][0]
    assert spec["filename"] == "Drawings A-101.pdf" and len(list(tmp_path.iterdir())) == 1  # stored under a random name
    assert (await client.get(f"/v1/attachments/{spec['id']}", headers=other_org)).status_code == 404
    got = await client.get(f"/v1/attachments/{spec['id']}", headers=admin)
    assert got.content == PDF and got.headers["content-disposition"].startswith("attachment") and got.headers["content-type"] == "application/octet-stream"

    # Files are part of what the buyer approves: changing them after sign-off voids it.
    deadline = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    await client.patch(base, headers=admin, json={"scope_summary": SCOPE, "submission_deadline": deadline})
    await client.post(f"{base}/invitations", headers=admin, json={"company_ids": o.suppliers})
    buyer = (await client.post(f"{base}/buyer-link", headers=admin)).json()["buyer_token"]
    assert (await client.get(f"{PUB}/buyer?token={buyer}")).json()["attachments"][0]["filename"] == "Drawings A-101.pdf"
    assert (await client.get(f"{PUB}/attachments/{spec['id']}?token={buyer}")).content == PDF
    await client.post(f"{PUB}/buyer/approve", json={"token": buyer, "name": "Dana Buyer"})
    added = (await up("Spec section 26.pdf", PDF)).json()
    assert added["buyer_approved_at"] is None and added["status"] == "draft"
    buyer = (await client.post(f"{base}/buyer-link", headers=admin)).json()["buyer_token"]
    await client.post(f"{PUB}/buyer/approve", json={"token": buyer, "name": "Dana Buyer"})
    appr = (await client.post(f"{base}/issue", headers=admin)).json()["approval_request_id"]
    await client.post(f"/v1/approvals/{appr}/approve", headers=admin, json={})
    assert (await up("late.pdf", PDF)).status_code == 409  # frozen once issued
    assert (await client.delete(f"{base}/attachments/{spec['id']}", headers=admin)).status_code == 409

    detail = (await client.get(base, headers=admin)).json()
    tok = {}
    for inv in detail["invitations"]:
        tok[inv["company"]] = (await client.post(f"{base}/invitations/{inv['id']}/link", headers=admin)).json()["supplier_token"]
    a, b = tok["Alpha Electric Ltd"], tok["Bravo Electric Inc"]
    sup = lambda token, name="quote.pdf": client.post(f"{PUB}/bid/attachments", data={"token": token}, files={"file": (name, PDF)})  # noqa: E731

    assert len((await client.get(f"{PUB}/bid?token={a}")).json()["attachments"]) == 2  # suppliers see the request's files
    assert (await client.get(f"{PUB}/attachments/{spec['id']}?token={a}")).content == PDF
    assert (await sup(a)).status_code == 409  # a bid must exist first
    await client.post(f"{PUB}/bid", json=_bid(a, "1000000.00"))
    await client.post(f"{PUB}/bid", json=_bid(b, "1100000.00"))
    file_a = (await sup(a, "Alpha quote.pdf")).json()["id"]
    file_b = (await sup(b, "Bravo quote.pdf")).json()["id"]
    assert (await client.get(f"{PUB}/bid?token={a}")).json()["your_files"] == [{"id": file_a, "filename": "Alpha quote.pdf", "size_bytes": len(PDF), "media_type": "application/pdf"}]
    assert (await client.get(f"{PUB}/attachments/{file_a}?token={a}")).content == PDF
    # One supplier cannot fetch another's bid document; nor can the buyer link; nor the operator before close.
    assert (await client.get(f"{PUB}/attachments/{file_b}?token={a}")).status_code == 403
    assert (await client.get(f"{PUB}/attachments/{file_a}?token={buyer}")).status_code == 403
    assert (await client.get(f"/v1/attachments/{file_a}", headers=admin)).status_code == 403
    sealed = (await client.get(base, headers=admin)).json()
    assert all(i["bid_attachments"] == [] for i in sealed["invitations"]) and "quote.pdf" not in str(sealed)

    await _past_deadline(factory, eid)
    assert (await sup(a, "too late.pdf")).status_code == 410
    await client.post(f"{base}/close", headers=admin)
    opened = (await client.get(base, headers=admin)).json()
    assert sorted(f["filename"] for i in opened["invitations"] for f in i["bid_attachments"]) == ["Alpha quote.pdf", "Bravo quote.pdf"]
    assert (await client.get(f"/v1/attachments/{file_a}", headers=admin)).content == PDF
