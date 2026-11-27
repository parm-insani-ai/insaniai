from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update

from insani_api.core.config import settings
from insani_api.models import ApprovalRequest, AuditLog, Evidence, Source
from insani_api.services import orchestrator
from tests.conftest import make_user


async def _queue(client, headers, agent, **extra):
    r = await client.post("/v1/agent-runs", headers=headers, json={"agent": agent, **extra})
    assert r.status_code == 202, r.text
    return r.json()


async def _run(client, headers, factory, agent, **extra):
    run = await _queue(client, headers, agent, **extra)
    assert await orchestrator.process_next(factory) is not None
    return (await client.get(f"/v1/agent-runs/{run['id']}", headers=headers)).json()


async def _count(factory, model):
    async with factory() as db:
        return (await db.execute(select(func.count()).select_from(model))).scalar_one()


async def test_development_discovery_end_to_end(client, admin, factory):
    run = await _run(client, admin, factory, "discovery_dev")
    assert run["status"] == "succeeded", run
    out = run["outputs_json"]
    assert out["data_source"] == "mock" and out["created"] > 0 and out["created"] == out["fetched"] - out["rejected"]

    devs = (await client.get("/v1/developments", headers=admin)).json()
    assert devs["total"] == out["created"]

    # Every discovered development has evidence with a source URL.
    for dev in devs["items"]:
        ev = (
            await client.get(
                f"/v1/evidence?entity_type=development&entity_id={dev['id']}", headers=admin
            )
        ).json()
        assert ev, dev["name"]
        assert all(e["source_url"] for e in ev)
        assert "name" in {e["field_name"] for e in ev}

    # Running again changes nothing: no duplicate rows, sources or evidence.
    before = (await _count(factory, Evidence), await _count(factory, Source))
    again = await _run(client, admin, factory, "discovery_dev")
    assert again["status"] == "succeeded"
    assert again["outputs_json"]["created"] == 0
    assert again["outputs_json"]["updated"] == out["created"]
    assert (await client.get("/v1/developments", headers=admin)).json()["total"] == devs["total"]
    assert (await _count(factory, Evidence), await _count(factory, Source)) == before


async def test_business_discovery(client, admin, factory):
    run = await _run(client, admin, factory, "discovery_biz")
    assert run["status"] == "succeeded", run
    cos = (await client.get("/v1/companies?limit=200", headers=admin)).json()
    assert cos["total"] == run["outputs_json"]["created"] > 0
    # Discovery never promotes a company beyond `discovered`.
    assert {c["participation_status"] for c in cos["items"]} == {"discovered"}
    with_caps = 0
    for c in cos["items"]:
        d = (await client.get(f"/v1/companies/{c['id']}", headers=admin)).json()
        with_caps += bool(d["capabilities"])
    assert with_caps > 0
    ov = (await client.get("/v1/overview", headers=admin)).json()
    assert ov["companies"] == cos["total"] and ov["active_participants"] == 0 and ov["has_mock_data"]


async def test_idempotency_key_and_validation(client, admin, factory):
    a = await _queue(client, admin, "discovery_dev", idempotency_key="k1")
    b = await _queue(client, admin, "discovery_dev", idempotency_key="k1")
    assert a["id"] == b["id"]
    assert (await client.get("/v1/agent-runs", headers=admin)).json()["total"] == 1
    assert (
        await client.post("/v1/agent-runs", headers=admin, json={"agent": "no_such_agent"})
    ).status_code == 404
    assert (
        await client.post(
            "/v1/agent-runs", headers=admin, json={"agent": "discovery_dev", "inputs": {"region": 5}}
        )
    ).status_code == 422


async def test_agent_cannot_call_ungranted_tool(client, admin, factory, monkeypatch):
    # The discovery agent is granted only its two tools.
    agent = orchestrator.AGENTS["discovery_dev"]
    monkeypatch.setattr(agent, "tools", ["fetch_developments"])
    monkeypatch.setattr(orchestrator, "MAX_ATTEMPTS", 1)
    run = await _run(client, admin, factory, "discovery_dev")
    assert run["status"] == "failed"
    assert "No tool 'upsert_development'" in run["error_message"]
    # The failed run's writes were rolled back.
    assert (await client.get("/v1/developments", headers=admin)).json()["total"] == 0


async def test_live_mode_fails_loudly_instead_of_using_mock(client, admin, factory, monkeypatch):
    # A source that does not exist must fail the run, never quietly use mock data.
    monkeypatch.setattr(settings, "business_source", "ns_registry")
    monkeypatch.setattr(settings, "development_source", "something_else")
    for agent in ("discovery_biz", "discovery_dev"):
        run = await _run(client, admin, factory, agent)
        assert run["status"] == "failed", run
        assert "LiveAdapterNotConfigured" in run["error_message"]
    assert (await client.get("/v1/developments", headers=admin)).json()["total"] == 0
    assert (await client.get("/v1/companies", headers=admin)).json()["total"] == 0
    assert (await client.get("/v1/overview", headers=admin)).json()["has_mock_data"] is False


async def test_failed_run_is_retried_then_fails(client, admin, factory, monkeypatch):
    async def boom(**_):
        raise RuntimeError("upstream down")

    from insani_api.adapters.discovery import mock_hrm

    monkeypatch.setattr(mock_hrm, "fetch_developments", boom)
    run = await _queue(client, admin, "discovery_dev")
    statuses = []
    for _ in range(orchestrator.MAX_ATTEMPTS):
        assert await orchestrator.process_next(factory) is not None
        statuses.append((await client.get(f"/v1/agent-runs/{run['id']}", headers=admin)).json()["status"])
    assert statuses == ["queued", "queued", "failed"]
    assert await orchestrator.process_next(factory) is None
    assert (await client.get("/v1/overview", headers=admin)).json()["agent_runs_failed"] == 1


async def test_emergency_stop(client, admin, factory):
    assert (await client.post("/v1/agents/pause", headers=admin)).status_code == 204
    run = await _queue(client, admin, "discovery_dev")
    assert await orchestrator.process_next(factory) is None
    assert (await client.get(f"/v1/agent-runs/{run['id']}", headers=admin)).json()["status"] == "queued"
    assert (await client.get("/v1/overview", headers=admin)).json()["agents_paused"] is True
    assert (await client.post("/v1/agents/resume", headers=admin)).status_code == 204
    assert await orchestrator.process_next(factory) is not None


async def test_runs_are_tenant_scoped(client, admin, other_org, factory):
    run = await _run(client, admin, factory, "discovery_dev")
    assert (await client.get(f"/v1/agent-runs/{run['id']}", headers=other_org)).status_code == 404
    assert (await client.get("/v1/agent-runs", headers=other_org)).json()["total"] == 0
    assert (await client.get("/v1/developments", headers=other_org)).json()["total"] == 0


# ── Approval gate ────────────────────────────────────────────────────
async def _blocked(client, admin, factory):
    run = await _run(client, admin, factory, "diagnostic")
    assert run["status"] == "blocked_awaiting_approval", run
    pending = (await client.get("/v1/approvals?status=pending", headers=admin)).json()
    assert pending["total"] == 1
    return run, pending["items"][0]


async def test_approve_executes_and_resumes_run(client, admin, factory):
    run, appr = await _blocked(client, admin, factory)
    assert appr["category"] == "diagnostic.echo"
    r = await client.post(f"/v1/approvals/{appr['id']}/approve", headers=admin, json={"note": "ok"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved" and r.json()["approved_by_user_id"]
    assert (await client.get(f"/v1/agent-runs/{run['id']}", headers=admin)).json()["status"] == "succeeded"
    # Cannot be decided twice.
    assert (
        await client.post(f"/v1/approvals/{appr['id']}/approve", headers=admin, json={})
    ).status_code == 409
    assert (
        await client.post(f"/v1/approvals/{appr['id']}/reject", headers=admin, json={})
    ).status_code == 409
    async with factory() as db:
        actions = set((await db.execute(select(AuditLog.action))).scalars())
    assert {"approval.proposed", "approval.approved", "approval.executed"} <= actions, actions


async def test_reject_cancels_run(client, admin, factory):
    run, appr = await _blocked(client, admin, factory)
    r = await client.post(f"/v1/approvals/{appr['id']}/reject", headers=admin, json={"note": "no"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert (await client.get(f"/v1/agent-runs/{run['id']}", headers=admin)).json()["status"] == "cancelled"
    async with factory() as db:
        actions = set((await db.execute(select(AuditLog.action))).scalars())
    assert "approval.executed" not in actions


async def test_expired_approval_cannot_be_approved(client, admin, factory):
    run, appr = await _blocked(client, admin, factory)
    async with factory() as db:
        await db.execute(
            update(ApprovalRequest).values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
        )
        await db.commit()
    r = await client.post(f"/v1/approvals/{appr['id']}/approve", headers=admin, json={})
    assert r.status_code == 409
    lst = (await client.get("/v1/approvals", headers=admin)).json()["items"][0]
    assert lst["status"] == "expired"
    assert (
        await client.get(f"/v1/agent-runs/{run['id']}", headers=admin)
    ).json()["status"] == "blocked_awaiting_approval"


async def test_only_approvers_in_same_org_can_decide(client, admin, other_org, factory):
    _, appr = await _blocked(client, admin, factory)
    url = f"/v1/approvals/{appr['id']}/approve"
    reader = await make_user(client, admin, "r@insani-test.com", "read_only")
    bizdev = await make_user(client, admin, "b@insani-test.com", "business_dev")
    assert (await client.post(url, headers=reader, json={})).status_code == 403
    assert (await client.post(url, headers=bizdev, json={})).status_code == 403
    assert (await client.post(url, headers=other_org, json={})).status_code == 404
    assert (await client.get("/v1/approvals", headers=other_org)).json()["total"] == 0
    assert (await client.get("/v1/approvals?status=pending", headers=admin)).json()["total"] == 1


async def test_action_without_handler_or_external_is_refused(client, admin, factory, monkeypatch):
    from insani_api.services import action_executor

    _, appr = await _blocked(client, admin, factory)
    url = f"/v1/approvals/{appr['id']}/approve"

    # An external action is refused while EXTERNAL_ACTIONS_ENABLED is false.
    handler = action_executor.HANDLERS["diagnostic.echo"][0]
    monkeypatch.setitem(action_executor.HANDLERS, "diagnostic.echo", (handler, True))
    r = await client.post(url, headers=admin, json={})
    assert r.status_code == 422
    # A category with no handler is refused.
    monkeypatch.delitem(action_executor.HANDLERS, "diagnostic.echo")
    assert (await client.post(url, headers=admin, json={})).status_code == 422
    # Neither attempt consumed the approval.
    assert (await client.get("/v1/approvals?status=pending", headers=admin)).json()["total"] == 1
