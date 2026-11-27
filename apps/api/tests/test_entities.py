from tests.conftest import make_user


async def _dev(client, headers, name="Quinpool Tower", address="6100 Quinpool Rd"):
    r = await client.post("/v1/developments", headers=headers, json={"name": name, "address": address})
    assert r.status_code == 201, r.text
    return r.json()


async def test_development_crud_and_dedupe(client, admin):
    dev = await _dev(client, admin)
    assert dev["confidence"] == "inferred"  # no source, so never above inferred
    dup = await client.post(
        "/v1/developments", headers=admin, json={"name": "Other name", "address": "6100 QUINPOOL RD."}
    )
    assert dup.status_code == 409

    r = await client.patch(f"/v1/developments/{dev['id']}", headers=admin, json={"floors": 12})
    assert r.status_code == 200 and r.json()["floors"] == 12
    lst = await client.get("/v1/developments?q=quinpool", headers=admin)
    assert lst.json()["total"] == 1
    assert (await client.get("/v1/developments?q=zzz", headers=admin)).json()["total"] == 0


async def test_company_crud(client, admin):
    r = await client.post("/v1/companies", headers=admin, json={"legal_name": "Harbour Electric Ltd"})
    assert r.status_code == 201
    c = r.json()
    assert c["participation_status"] == "discovered"
    assert (
        await client.post("/v1/companies", headers=admin, json={"legal_name": "harbour electric ltd"})
    ).status_code == 409
    bad = await client.patch(
        f"/v1/companies/{c['id']}", headers=admin, json={"participation_status": "made_up"}
    )
    assert bad.status_code == 422
    detail = await client.get(f"/v1/companies/{c['id']}", headers=admin)
    assert detail.status_code == 200 and detail.json()["capabilities"] == []


async def test_tenant_isolation(client, admin, other_org):
    dev = await _dev(client, admin)
    co = (await client.post("/v1/companies", headers=admin, json={"legal_name": "A Co"})).json()

    assert (await client.get("/v1/developments", headers=other_org)).json()["total"] == 0
    assert (await client.get("/v1/companies", headers=other_org)).json()["total"] == 0
    assert (await client.get(f"/v1/developments/{dev['id']}", headers=other_org)).status_code == 404
    assert (
        await client.patch(f"/v1/developments/{dev['id']}", headers=other_org, json={"floors": 1})
    ).status_code == 404
    assert (await client.get(f"/v1/companies/{co['id']}", headers=other_org)).status_code == 404
    assert (
        await client.get(
            f"/v1/evidence?entity_type=development&entity_id={dev['id']}", headers=other_org
        )
    ).status_code == 404
    assert (
        await client.post(
            "/v1/opportunities",
            headers=other_org,
            json={"development_id": dev["id"], "category_slug": "electrical", "title": "x"},
        )
    ).status_code == 404
    assert (await client.get("/v1/overview", headers=other_org)).json()["developments"] == 0


async def test_opportunity_state_machine(client, admin):
    dev = await _dev(client, admin)
    r = await client.post(
        "/v1/opportunities",
        headers=admin,
        json={"development_id": dev["id"], "category_slug": "electrical", "title": "Electrical package"},
    )
    assert r.status_code == 201, r.text
    opp = r.json()
    assert opp["stage"] == "discovered"
    url = f"/v1/opportunities/{opp['id']}/transition"

    # Stages cannot be skipped.
    assert (await client.post(url, headers=admin, json={"to_stage": "matched"})).status_code == 409
    assert (await client.post(url, headers=admin, json={"to_stage": "tender_issued"})).status_code == 409
    assert (await client.post(url, headers=admin, json={"to_stage": "nonsense"})).status_code == 409

    for stage in [
        "researched", "matched", "pending_verification", "buyer_contacted",
        "demand_verified", "buyer_authorization_obtained", "procurement_preparation",
    ]:
        r = await client.post(url, headers=admin, json={"to_stage": stage})
        assert r.status_code == 200, f"{stage}: {r.text}"

    # A tender cannot be issued without a buyer-approved procurement event.
    r = await client.post(url, headers=admin, json={"to_stage": "tender_issued"})
    assert r.status_code == 409 and "buyer-approved" in r.json()["detail"]
    assert (await client.get(f"/v1/opportunities/{opp['id']}", headers=admin)).json()[
        "stage"
    ] == "procurement_preparation"

    reader = await make_user(client, admin, "r@insani-test.com", "read_only")
    assert (await client.post(url, headers=reader, json={"to_stage": "cancelled"})).status_code == 403


async def test_unknown_category_rejected(client, admin):
    dev = await _dev(client, admin)
    r = await client.post(
        "/v1/opportunities",
        headers=admin,
        json={"development_id": dev["id"], "category_slug": "underwater_basket_weaving", "title": "x"},
    )
    assert r.status_code == 422
