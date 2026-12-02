"""Phase 8: alerts, audit trail, response hardening."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from insani_api.core import ops_metrics
from insani_api.models import AgentRun, ApprovalRequest
from insani_api.services import orchestrator
from tests.conftest import make_user
from tests.test_phase2 import _run


async def _codes(client, headers):
    return [a["code"] for a in (await client.get("/v1/ops/status", headers=headers)).json()["alerts"]]


async def test_alerts_fire_at_the_documented_thresholds(client, admin, other_org, factory, monkeypatch):
    ops_metrics.reset()
    assert await _codes(client, admin) == []

    # A run nobody picks up: the worker is not running.
    await client.post("/v1/agent-runs", headers=admin, json={"agent": "diagnostic"})
    assert await _codes(client, admin) == []  # only just queued
    async with factory() as db:
        await db.execute(update(AgentRun).values(created_at=datetime.now(timezone.utc) - timedelta(minutes=30)))
        await db.commit()
    assert await _codes(client, admin) == ["worker_stalled"]
    # Paused on purpose: the run is meant to wait, so the worker is not blamed.
    await client.post("/v1/agents/pause", headers=admin)
    assert await _codes(client, admin) == []
    await client.post("/v1/agents/resume", headers=admin)
    assert await _codes(client, admin) == ["worker_stalled"]
    await orchestrator.process_next(factory)

    # The diagnostic run left an approval waiting; after a day that alerts too.
    async with factory() as db:
        await db.execute(update(ApprovalRequest).values(created_at=datetime.now(timezone.utc) - timedelta(hours=30)))
        await db.commit()
    status = (await client.get("/v1/ops/status", headers=admin)).json()
    assert [a["code"] for a in status["alerts"]] == ["approval_queue_age"] and status["oldest_pending_approval_hours"] >= 30

    # More than 5% of finished runs failing in 24 hours (with enough runs to mean something).
    monkeypatch.setattr(orchestrator, "MAX_ATTEMPTS", 1)
    for _ in range(18):
        await _run(client, admin, factory, "discovery_dev", {"source": "mock"})
    assert "agent_failure_rate" not in await _codes(client, admin)
    for _ in range(2):
        await _run(client, admin, factory, "discovery_biz", {"source": "hrm_permits"})  # wrong kind: fails
    status = (await client.get("/v1/ops/status", headers=admin)).json()
    assert (status["agent_runs_24h"], status["agent_runs_failed_24h"]) == (20, 2)
    assert "agent_failure_rate" in [a["code"] for a in status["alerts"]]

    # Buyer and supplier pages returning server errors.
    for i in range(30):
        ops_metrics.record("/v1/public/procurement/bid", 500 if i == 0 else 200)
    ops_metrics.record("/v1/companies", 500)  # not a public page: ignored
    status = (await client.get("/v1/ops/status", headers=admin)).json()
    assert status["public_requests_last_hour"] == 30 and "public_pages_failing" in [a["code"] for a in status["alerts"]]
    ops_metrics.reset()

    # Another organization's problems are not this organization's alerts.
    assert await _codes(client, other_org) == []


async def test_audit_log_is_admin_only_scoped_and_filterable(client, admin, other_org):
    dev = (await client.post("/v1/developments", headers=admin, json={"name": "Audit Tower"})).json()
    await client.patch(f"/v1/developments/{dev['id']}", headers=admin, json={"floors": 9})
    log = (await client.get("/v1/audit-log", headers=admin)).json()
    actions = [e["action"] for e in log["items"]]
    assert actions[:2] == ["development.updated", "development.created"] and log["items"][0]["actor"] == "Admin"
    assert log["items"][0]["before"] == {"floors": None} and log["items"][0]["after"] == {"floors": 9}
    one = (await client.get(f"/v1/audit-log?entity_id={dev['id']}&action=development.upd", headers=admin)).json()
    assert one["total"] == 1

    operator = await make_user(client, admin, "op@insani-test.com", "operator")
    assert (await client.get("/v1/audit-log", headers=operator)).status_code == 403
    assert (await client.get("/v1/audit-log", headers=other_org)).json()["total"] == 0
    for method in ("post", "put", "patch", "delete"):  # the trail cannot be changed through the API
        assert (await getattr(client, method)("/v1/audit-log", headers=admin)).status_code == 405


async def test_response_hardening(client, admin):
    r = await client.get("/v1/overview", headers=admin)
    assert r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    page = await client.get("/v1/public/unsubscribe?token=whatever-token")
    assert "default-src 'none'" in page.headers["content-security-policy"] and "<script" not in page.text
    hostile = await client.get("/v1/public/unsubscribe", params={"token": '"><script>alert(1)</script>'})
    assert "<script>" not in hostile.text
    # Errors do not leak internals.
    bad = await client.get("/v1/developments/not-a-uuid", headers=admin)
    assert bad.status_code == 422 and "Traceback" not in bad.text and "sqlalchemy" not in bad.text.lower()
