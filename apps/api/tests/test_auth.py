from tests.conftest import PASSWORD, bootstrap, make_user


async def test_bootstrap_only_once(client):
    await bootstrap(client)
    r = await client.post(
        "/v1/auth/bootstrap",
        json={"organization_name": "X", "name": "X", "email": "x@insani-test.com", "password": PASSWORD},
    )
    assert r.status_code == 409


async def test_weak_password_rejected(client):
    r = await client.post(
        "/v1/auth/bootstrap",
        json={"organization_name": "X", "name": "X", "email": "x@insani-test.com", "password": "short"},
    )
    assert r.status_code == 422


async def test_login_and_me(client, admin):
    assert (await client.get("/v1/auth/me")).status_code == 401
    assert (await client.get("/v1/auth/me", headers={"Authorization": "Bearer junk"})).status_code == 401
    me = await client.get("/v1/auth/me", headers=admin)
    assert me.status_code == 200 and me.json()["role"] == "admin"
    assert "password" not in me.text

    bad = await client.post(
        "/v1/auth/login", json={"email": "admin@insani-test.com", "password": "wrong-password-123"}
    )
    assert bad.status_code == 401
    unknown = await client.post(
        "/v1/auth/login", json={"email": "nobody@insani-test.com", "password": "wrong-password-123"}
    )
    assert unknown.status_code == 401 and unknown.json() == bad.json()


async def test_refresh_token_rotates_and_is_single_use(client, admin):
    r = await client.post("/v1/auth/login", json={"email": "admin@insani-test.com", "password": PASSWORD})
    old = r.json()["refresh_token"]
    r2 = await client.post("/v1/auth/refresh", json={"refresh_token": old})
    assert r2.status_code == 200
    new = r2.json()["refresh_token"]
    assert new != old
    assert (await client.post("/v1/auth/refresh", json={"refresh_token": old})).status_code == 401

    # A refresh token is not accepted as an access token.
    assert (await client.get("/v1/auth/me", headers={"Authorization": f"Bearer {new}"})).status_code == 401

    await client.post("/v1/auth/logout", json={"refresh_token": new})
    assert (await client.post("/v1/auth/refresh", json={"refresh_token": new})).status_code == 401


async def test_role_enforcement(client, admin):
    reader = await make_user(client, admin, "reader@insani-test.com", "read_only")
    operator = await make_user(client, admin, "op@insani-test.com", "operator")

    assert (await client.get("/v1/developments", headers=reader)).status_code == 200
    assert (
        await client.post("/v1/developments", headers=reader, json={"name": "Nope"})
    ).status_code == 403
    assert (
        await client.post("/v1/agent-runs", headers=reader, json={"agent": "discovery_dev"})
    ).status_code == 403

    assert (await client.post("/v1/developments", headers=operator, json={"name": "OK"})).status_code == 201
    assert (await client.post("/v1/agents/pause", headers=operator)).status_code == 403
    assert (await client.get("/v1/users", headers=operator)).status_code == 403
    assert (
        await client.post(
            "/v1/users",
            headers=operator,
            json={"name": "x", "email": "y@insani-test.com", "password": PASSWORD, "role": "admin"},
        )
    ).status_code == 403


async def test_every_v1_route_requires_auth(client):
    from insani_api.main import app

    # The unsubscribe page is public by design: recipients have no account, the signed token is the credential.
    public = {"/v1/public/unsubscribe", "/v1/auth/status", "/v1/auth/bootstrap", "/v1/auth/login", "/v1/auth/refresh", "/v1/auth/logout"}
    checked = 0
    # The OpenAPI document is the framework's stable list of every route and method.
    for path, operations in app.openapi()["paths"].items():
        # Secure-link pages for buyers and suppliers: the token is the credential (tested in test_phase5, test_proactive).
        if not path.startswith("/v1") or path in public or path.startswith("/v1/public/"):
            continue
        url = path.replace("{", "").replace("}", "")
        for method in operations:
            r = await client.request(method.upper(), url, json={})
            assert r.status_code == 401, f"{method} {path} -> {r.status_code}"
            checked += 1
    assert checked > 60


async def test_status_reports_bootstrap_state(client):
    assert (await client.get("/v1/auth/status")).json() == {"needs_bootstrap": True}
    await bootstrap(client)
    assert (await client.get("/v1/auth/status")).json() == {"needs_bootstrap": False}
