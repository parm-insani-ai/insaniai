"""Phases 5 and 6: buyer sign-off, sealed bids by secure link, comparison, award, fees."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import select, update

from insani_api.models import AuditLog, ProcurementEvent, Transaction
from insani_api.services import orchestrator
from tests.conftest import make_user

PUB = "/v1/public/procurement"
SCOPE = "Supply and install the complete electrical system for a 22-storey mixed-use building."


def _bid(token, price, by="Estimator", **extra):
    return {"token": token, "total_price": price, "submitted_by": by, "validity_days": 60,
            "declarations": {"insured": True, "wcb_clearance": True}, **extra}


@pytest.fixture
async def rfq(client, admin, factory):
    dev = (await client.post("/v1/developments", headers=admin, json={"name": "Wyse Tower", "address": "112 Wyse Rd"})).json()
    names = ["Harbour Developments Ltd", "Alpha Electric Ltd", "Bravo Electric Inc", "Charlie Power Co", "Cold Lead Wiring"]
    await client.post("/v1/companies/import", headers=admin, json={"rows": [{"legal_name": n} for n in names]})
    cos = {c["legal_name"]: c["id"] for c in (await client.get("/v1/companies", headers=admin)).json()["items"]}
    for n in names[1:4]:
        await client.patch(f"/v1/companies/{cos[n]}", headers=admin, json={"participation_status": "interested"})
    opp = (await client.post("/v1/opportunities", headers=admin, json={
        "development_id": dev["id"], "category_slug": "electrical", "title": "Electrical — Wyse Tower"})).json()["id"]

    async def advance(*stages):
        for s in stages:
            r = await client.post(f"/v1/opportunities/{opp}/transition", headers=admin, json={"to_stage": s})
            assert r.status_code == 200, (s, r.text)

    await advance("researched", "matched", "pending_verification", "buyer_contacted", "demand_verified")
    return NS(opp=opp, cos=cos, advance=advance, suppliers=[cos[n] for n in names[1:4]])


async def _stage(client, admin, opp):
    return (await client.get(f"/v1/opportunities/{opp}", headers=admin)).json()["stage"]


async def _issued(client, admin, o, factory, closes_in_days=7):
    """Drive a request all the way to issued; returns (event id, {company id: supplier token})."""
    await o.advance("buyer_authorization_obtained")
    assert (await client.put(f"/v1/opportunities/{o.opp}/buyer", headers=admin, json={"company_id": o.cos["Harbour Developments Ltd"]})).status_code == 204
    event = (await client.post(f"/v1/opportunities/{o.opp}/procurement-event", headers=admin)).json()
    eid = event["id"]
    deadline = (datetime.now(timezone.utc) + timedelta(days=closes_in_days)).isoformat()
    await client.patch(f"/v1/procurement-events/{eid}", headers=admin, json={"scope_summary": SCOPE, "submission_deadline": deadline})
    await client.post(f"/v1/procurement-events/{eid}/invitations", headers=admin, json={"company_ids": o.suppliers})
    token = (await client.post(f"/v1/procurement-events/{eid}/buyer-link", headers=admin)).json()["buyer_token"]
    assert (await client.post(f"{PUB}/buyer/approve", json={"token": token, "name": "Dana Buyer"})).status_code == 200
    appr = (await client.post(f"/v1/procurement-events/{eid}/issue", headers=admin)).json()["approval_request_id"]
    assert (await client.post(f"/v1/approvals/{appr}/approve", headers=admin, json={})).status_code == 200
    detail = (await client.get(f"/v1/procurement-events/{eid}", headers=admin)).json()
    tokens = {}
    for inv in detail["invitations"]:
        r = await client.post(f"/v1/procurement-events/{eid}/invitations/{inv['id']}/link", headers=admin)
        tokens[inv["company_id"]] = r.json()["supplier_token"]
    return eid, tokens


async def _past_deadline(factory, eid):
    async with factory() as db:
        await db.execute(update(ProcurementEvent).where(ProcurementEvent.id == eid)
                         .values(submission_deadline=datetime.now(timezone.utc) - timedelta(minutes=1)))
        await db.commit()


async def test_request_needs_buyer_then_operator_approval_before_issue(client, admin, other_org, factory, rfq):
    o = rfq
    url = f"/v1/opportunities/{o.opp}/procurement-event"
    r = await client.post(url, headers=admin)
    assert r.status_code == 409 and "buyer has authorized" in r.json()["detail"]  # too early
    await o.advance("buyer_authorization_obtained")
    assert "Set the buyer" in (await client.post(url, headers=admin)).json()["detail"]
    await client.put(f"/v1/opportunities/{o.opp}/buyer", headers=admin, json={"company_id": o.cos["Harbour Developments Ltd"]})
    event = (await client.post(url, headers=admin)).json()
    eid = event["id"]
    assert event["status"] == "draft" and event["buyer"] == "Harbour Developments Ltd"
    assert await _stage(client, admin, o.opp) == "procurement_preparation"
    assert (await client.post(url, headers=admin)).status_code == 409  # one request per opportunity

    base = f"/v1/procurement-events/{eid}"
    assert "scope" in (await client.post(f"{base}/buyer-link", headers=admin)).json()["detail"].lower()
    deadline = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    await client.patch(base, headers=admin, json={"scope_summary": SCOPE, "submission_deadline": deadline})

    # Only companies that said they are interested can be invited.
    cold = await client.post(f"{base}/invitations", headers=admin, json={"company_ids": [o.cos["Cold Lead Wiring"]]})
    assert cold.status_code == 409 and "Cold Lead Wiring" in cold.json()["detail"]
    assert len((await client.post(f"{base}/invitations", headers=admin, json={"company_ids": o.suppliers})).json()["invitations"]) == 3

    # Not issuable without the buyer; supplier links do not exist yet.
    assert "buyer must approve" in (await client.post(f"{base}/issue", headers=admin)).json()["detail"]
    inv = (await client.get(base, headers=admin)).json()["invitations"][0]["id"]
    assert (await client.post(f"{base}/invitations/{inv}/link", headers=admin)).status_code == 409

    # Buyer link: forged tokens fail, a new link kills the old one, changes can be requested.
    first = (await client.post(f"{base}/buyer-link", headers=admin)).json()["buyer_token"]
    assert (await client.get(f"{PUB}/buyer?token={'x' * 43}")).status_code == 403
    page = (await client.get(f"{PUB}/buyer?token={first}")).json()
    assert page["scope_summary"] == SCOPE and page["trade"] == "Electrical" and "buyer_token_hash" not in str(page)
    r = await client.post(f"{PUB}/buyer/request-changes", json={"token": first, "name": "Dana Buyer", "note": "Add the parkade lighting"})
    assert r.status_code == 200
    back = (await client.get(base, headers=admin)).json()
    assert back["status"] == "draft" and "parkade lighting" in back["buyer_change_request"]
    second = (await client.post(f"{base}/buyer-link", headers=admin)).json()["buyer_token"]
    assert (await client.get(f"{PUB}/buyer?token={first}")).status_code == 403

    # Approval is idempotent: the second click changes nothing.
    a1 = (await client.post(f"{PUB}/buyer/approve", json={"token": second, "name": "Dana Buyer"})).json()
    a2 = (await client.post(f"{PUB}/buyer/approve", json={"token": second, "name": "Someone Else"})).json()
    assert (a1["already_approved"], a2["already_approved"]) == (False, True) and a1["approved_at"] == a2["approved_at"]
    assert (await client.get(base, headers=admin)).json()["buyer_approver_name"] == "Dana Buyer"
    async with factory() as db:
        approvals = [a for a in (await db.execute(select(AuditLog.action))).scalars() if a == "procurement.buyer_approved"]
    assert len(approvals) == 1

    # Editing after sign-off voids it: the buyer approved a different text.
    await client.patch(base, headers=admin, json={"scope_summary": SCOPE + " Including the parkade."})
    assert (await client.get(base, headers=admin)).json()["buyer_approved_at"] is None
    third = (await client.post(f"{base}/buyer-link", headers=admin)).json()["buyer_token"]
    await client.post(f"{PUB}/buyer/approve", json={"token": third, "name": "Dana Buyer"})

    # Issue needs an operator approval too; nothing changes until it is approved.
    reader = await make_user(client, admin, "r@insani-test.com", "read_only")
    assert (await client.post(f"{base}/issue", headers=reader)).status_code == 403
    assert (await client.get(base, headers=other_org)).status_code == 404
    appr = (await client.post(f"{base}/issue", headers=admin)).json()["approval_request_id"]
    assert (await client.post(f"{base}/issue", headers=admin)).status_code == 409  # already waiting
    assert await _stage(client, admin, o.opp) == "procurement_preparation"
    assert (await client.post(f"/v1/approvals/{appr}/approve", headers=admin, json={})).status_code == 200
    assert (await client.get(base, headers=admin)).json()["status"] == "issued"
    assert await _stage(client, admin, o.opp) == "tender_issued"
    assert (await client.patch(base, headers=admin, json={"title": "Changed"})).status_code == 409  # frozen once issued


async def test_bids_are_sealed_private_and_closed_at_the_deadline(client, admin, factory, rfq):
    eid, tokens = await _issued(client, admin, rfq, factory)
    a, b, c = (tokens[i] for i in rfq.suppliers)
    base = f"/v1/procurement-events/{eid}"

    view = (await client.get(f"{PUB}/bid?token={a}")).json()
    assert view["invited_company"] == "Alpha Electric Ltd" and view["open"] is True and view["your_bid"] is None
    assert (await client.get(f"{PUB}/bid?token={'y' * 43}")).status_code == 403

    bid_a = (await client.post(f"{PUB}/bid", json=_bid(a, "1000000.00", exclusions="Fire alarm"))).json()
    bid_b = (await client.post(f"{PUB}/bid", json=_bid(b, "1234567.89"))).json()
    revised = (await client.post(f"{PUB}/bid", json=_bid(a, "990000.00", exclusions="Fire alarm"))).json()
    assert revised["id"] == bid_a["id"] and revised["total_price"] == "990000.00" and revised["revisions"] == 1
    assert (await client.post(f"{PUB}/bid", json=_bid(a, "-5"))).status_code == 422

    # Supplier A cannot read supplier B's bid, by any route.
    assert (await client.get(f"{PUB}/bids/{bid_b['id']}?token={a}")).status_code == 403
    assert (await client.get(f"{PUB}/bids/{bid_a['id']}?token={a}")).json()["total_price"] == "990000.00"
    mine = (await client.get(f"{PUB}/bid?token={a}")).text
    assert "1234567.89" not in mine and "Bravo" not in mine and "Charlie" not in mine

    # Questions: private until an operator publishes; published answers do not name the asker.
    await client.post(f"{PUB}/question", json={"token": a, "question": "Is the parkade lighting in scope?"})
    assert (await client.get(f"{PUB}/bid?token={b}")).json()["answers"] == []
    q = (await client.get(base, headers=admin)).json()["questions"][0]["id"]
    await client.post(f"{base}/questions/{q}/answer", headers=admin, json={"answer": "Yes, levels P1 to P3.", "publish": True})
    seen_by_b = (await client.get(f"{PUB}/bid?token={b}")).json()
    assert seen_by_b["answers"] == [{"question": "Is the parkade lighting in scope?", "answer": "Yes, levels P1 to P3."}]
    assert "Alpha" not in str(seen_by_b)

    # Operators see who has bid, never how much, until the deadline has passed.
    sealed = (await client.get(base, headers=admin)).json()
    assert sealed["bids_sealed"] is True and "990000" not in str(sealed) and "1234567" not in str(sealed)
    assert sorted(i["has_bid"] for i in sealed["invitations"]) == [False, True, True]
    assert (await client.post(f"{base}/close", headers=admin)).status_code == 409  # not before the deadline
    assert (await client.post(f"{base}/evaluate", headers=admin)).status_code == 409

    assert (await client.post(f"{PUB}/decline", json={"token": c})).status_code == 200
    assert (await client.post(f"{PUB}/decline", json={"token": a})).status_code == 409  # already bid

    # A rotated link kills the old one.
    inv_b = next(i["id"] for i in sealed["invitations"] if i["company"] == "Bravo Electric Inc")
    new_b = (await client.post(f"{base}/invitations/{inv_b}/link", headers=admin)).json()["supplier_token"]
    assert (await client.get(f"{PUB}/bid?token={b}")).status_code == 403
    assert (await client.get(f"{PUB}/bid?token={new_b}")).json()["your_bid"]["total_price"] == "1234567.89"

    # After the deadline: read-only for suppliers, 410 on every change.
    await _past_deadline(factory, eid)
    for path, body in (("bid", _bid(a, "1.00")), ("decline", {"token": c}), ("question", {"token": a, "question": "One more thing?"})):
        assert (await client.post(f"{PUB}/{path}", json=body)).status_code == 410, path
    late = (await client.get(f"{PUB}/bid?token={a}")).json()
    assert late["open"] is False and late["your_bid"]["total_price"] == "990000.00"

    closed = (await client.post(f"{base}/close", headers=admin)).json()
    assert closed["bids_received"] == 2 and closed["bids_sealed"] is False
    assert sorted(str(i["total_price"]) for i in closed["invitations"]) == ["1234567.89", "990000.00", "None"]
    assert await _stage(client, admin, rfq.opp) == "bids_received"


async def test_comparison_award_and_fees(client, admin, other_org, factory, rfq):
    eid, tokens = await _issued(client, admin, rfq, factory)
    a, b, c = (tokens[i] for i in rfq.suppliers)
    base, opp = f"/v1/procurement-events/{eid}", rfq.opp
    await client.post(f"{PUB}/bid", json=_bid(a, "1000000.00"))
    await client.post(f"{PUB}/bid", json=_bid(b, "1100000.00", declarations={"insured": True}))  # no WCB confirmation
    await client.post(f"{PUB}/bid", json=_bid(c, "600000.00", exclusions="All fixtures"))
    await _past_deadline(factory, eid)
    await client.post(f"{base}/close", headers=admin)

    r = await client.post(f"{base}/evaluate", headers=admin)
    assert r.status_code == 202 and await orchestrator.process_next(factory) is not None
    run = (await client.get(f"/v1/agent-runs/{r.json()['agent_run_id']}", headers=admin)).json()
    assert run["status"] == "succeeded" and "Nothing has been awarded" in run["outputs_json"]["reminder"]
    detail = (await client.get(base, headers=admin)).json()
    ev = detail["evaluation"]
    rows = {x["company"]: x for x in ev["comparison"]["bids"]}
    assert ev["comparison"]["median_price"] == 1000000.0
    assert rows["Bravo Electric Inc"]["complete"] is False and any("workers' compensation" in f for f in rows["Bravo Electric Inc"]["flags"])
    assert any("30% below" in f for f in rows["Charlie Power Co"]["flags"]) and any("exclusions" in f for f in rows["Charlie Power Co"]["flags"])
    assert [s["company"] for s in ev["shortlist"]] == ["Charlie Power Co", "Alpha Electric Ltd"]  # complete bids, by price
    assert "award decision belongs to the buyer" in ev["summary"]
    assert await _stage(client, admin, opp) == "evaluation_completed"
    async with factory() as db:  # comparing bids awards nothing
        assert (await db.execute(select(Transaction))).first() is None

    # The buyer chose Alpha (not the lowest). Recording that needs a named decider and a second approval.
    alpha = rows["Alpha Electric Ltd"]["bid_id"]
    assert (await client.post(f"{base}/award", headers=admin, json={"bid_id": alpha, "decided_by": " "})).status_code == 409
    appr = (await client.post(f"{base}/award", headers=admin, json={"bid_id": alpha, "decided_by": "Dana Buyer", "note": "Scope complete"})).json()["approval_request_id"]
    assert await _stage(client, admin, opp) == "award_pending"
    assert (await client.get(base, headers=admin)).json()["award"] is None
    await client.post(f"/v1/approvals/{appr}/reject", headers=admin, json={"note": "Buyer changed their mind"})
    assert await _stage(client, admin, opp) == "evaluation_completed" and (await client.get(base, headers=admin)).json()["award"] is None

    appr = (await client.post(f"{base}/award", headers=admin, json={"bid_id": alpha, "decided_by": "Dana Buyer"})).json()["approval_request_id"]
    assert (await client.post(f"/v1/approvals/{appr}/approve", headers=admin, json={})).status_code == 200
    award = (await client.get(base, headers=admin)).json()["award"]
    assert (award["awarded_value"], award["decided_by"], award["winning_bid_id"]) == ("1000000.00", "Dana Buyer", alpha)
    assert await _stage(client, admin, opp) == "contract_awarded"

    # Fees: each step needs the one before it, and the amount is computed, not typed.
    fee = f"/v1/opportunities/{opp}/fee"
    assert "fee agreement first" in (await client.post(f"{fee}/earned", headers=admin, json={})).json()["detail"]
    assert (await client.post(f"/v1/opportunities/{opp}/transition", headers=admin, json={"to_stage": "fee_earned"})).status_code == 409
    agree = f"/v1/opportunities/{opp}/fee-agreement"
    assert (await client.put(agree, headers=admin, json={"fee_model": "percentage", "note": "x"})).status_code == 409
    assert (await client.put(agree, headers=admin, json={"fee_model": "percentage", "agreed_pct": "2.5", "note": ""})).status_code == 422
    ok = await client.put(agree, headers=admin, json={"fee_model": "percentage", "agreed_pct": "2.5", "note": "Signed by Alpha Electric, 30 Nov 2026"})
    assert ok.json() == {"state": "agreed"}
    before = (await client.get("/v1/revenue", headers=admin)).json()
    assert (before["agreed_not_yet_earned"], before["earned"]) == ("25000.00", "0.00")

    assert (await client.post(f"{fee}/invoiced", headers=admin, json={})).status_code == 409  # not earned yet
    earned = (await client.post(f"{fee}/earned", headers=admin, json={})).json()
    assert earned == {"state": "earned", "earned_amount": "25000.00"}
    assert (await client.put(agree, headers=admin, json={"fee_model": "fixed", "agreed_fee": "1", "note": "later"})).status_code == 409
    assert (await client.post(f"{fee}/collected", headers=admin, json={"reference": "x"})).status_code == 409  # not invoiced yet
    await client.post(f"{fee}/invoiced", headers=admin, json={})
    mid = (await client.get("/v1/revenue", headers=admin)).json()
    assert (mid["earned"], mid["invoiced"], mid["collected"]) == ("25000.00", "25000.00", "0.00")  # three distinct totals
    assert "payment reference" in (await client.post(f"{fee}/collected", headers=admin, json={})).json()["detail"]
    await client.post(f"{fee}/collected", headers=admin, json={"reference": "EFT 4471"})
    end = (await client.get("/v1/revenue", headers=admin)).json()
    assert (end["earned"], end["invoiced"], end["collected"], end["awarded_value"]) == ("25000.00",) * 3 + ("1000000.00",)
    assert await _stage(client, admin, opp) == "revenue_collected"
    assert (await client.get("/v1/revenue", headers=other_org)).json()["records"] == []


async def test_award_cannot_use_a_bid_from_elsewhere_or_skip_comparison(client, admin, factory, rfq):
    eid, tokens = await _issued(client, admin, rfq, factory)
    bid = (await client.post(f"{PUB}/bid", json=_bid(tokens[rfq.suppliers[0]], "500000.00"))).json()["id"]
    base = f"/v1/procurement-events/{eid}"
    body = {"bid_id": bid, "decided_by": "Dana Buyer"}
    assert (await client.post(f"{base}/award", headers=admin, json=body)).status_code == 409  # still open
    await _past_deadline(factory, eid)
    await client.post(f"{base}/close", headers=admin)
    assert (await client.post(f"{base}/award", headers=admin, json=body)).status_code == 409  # not compared yet
    r = await client.post(f"{base}/evaluate", headers=admin)
    await orchestrator.process_next(factory)
    assert (await client.post(f"{base}/award", headers=admin, json={**body, "bid_id": eid})).status_code == 409  # not a bid here
    assert (await client.post(f"{base}/award", headers=admin, json=body)).status_code == 202
