# Mardana — Testing Strategy

**Last updated:** 2026-11-27

## Test taxonomy

1. **Unit** — pure services, state-machine transitions, scoring maths.
2. **Integration** — API routes against a Postgres test database.
3. **Agent evaluation** — fixture-driven: each agent sees a canned
   corpus and its outputs are asserted (schema valid, evidence present,
   dedupe works, confidence tier correct).
4. **End-to-end** — Playwright drives the operator UI through the key
   workflows.
5. **Security** — authorization tests, bid-confidentiality tests,
   prompt-injection corpus.

## Test infrastructure

- Backend: `pytest`, `pytest-asyncio`, `httpx.AsyncClient` with
  `ASGITransport`, against a real PostgreSQL database (`insani_test`,
  override with `TEST_DATABASE_URL`). Tables are truncated before every
  test. Run: `cd apps/api && pytest`.
- Frontend: `npm run typecheck` and `npm run build`. Vitest and a
  committed Playwright suite are not set up yet.
- Agent evals: canned HTML/PDF/JSON fixtures under
  `apps/api/tests/agent_fixtures/`. Each agent eval runs with mock
  adapters so no live API is required.

## Phase acceptance criteria

### Phase 1 — Foundation

- Application boots via `uvicorn insani_api.main:app` without errors.
- `alembic upgrade head` creates every entity in `docs/DATABASE.md`.
- Operator can sign up, log in, and the session persists.
- Agent run can be queued and completes (no-op agent).
- Approval request can be created, approved, and executed; audit log
  rows written.
- Mock discovery adapter returns deterministic fixtures.

### Phase 2 — Market discovery

Status: met for developments (tested against recorded samples of the
live service, and run live). Business discovery has evidence for every
field but only from mock data or operator import.

- Running the dev-discovery agent twice against the same mock does not
  create duplicate `developments` rows (dedupe test).
- Running the biz-discovery agent produces companies with evidence rows
  for every factual field.
- UI displays "unknown" explicitly where source is missing.

### Phase 3 — Opportunity generation

- Changing a weight re-ranks matches without a code change.
- An opportunity in `researched` cannot skip to `tender_issued`.
- Evidence completeness shows a distinct score from match quality.

### Phase 4 — Commercial activation

- Attempting to draft outreach to a contact with suppression returns an
  error, not a draft.
- Approval rejection writes an `audit_log` row and does not send.
- Approved email passes through the send adapter with a correlation id.

### Phase 5 — Procurement

- Supplier A cannot GET supplier B's bid URL (403).
- Bid submission after deadline rejects with 410.
- Buyer approval of a tender advances state exactly once (idempotent).

### Phase 6 — Transactions and revenue

- `fee_earned` requires a signed fee agreement row.
- `revenue_collected` requires a confirmed payment input.
- Revenue dashboard shows earned, invoiced, and collected as three
  distinct totals.

### Phase 7 — Marketplace expansion

- Materials and equipment opportunities appear in the Command Center
  filtered by marketplace.
- No code fork — same state machine, same APIs.

### Phase 8 — Production readiness

- Backup restore completes on a fresh Postgres.
- Monitoring alerts fire for: failed agent run rate >5%, approval
  queue age >24h, bid portal 5xx rate >1%.
- Security scan passes (no critical findings).

## V1 success metrics (measured in production)

**Market coverage:** verified developments, discovered businesses,
qualified businesses, geographic coverage, supplier coverage per trade,
record freshness.

**Commercial performance:** opportunities generated, buyer-confirmed
opportunities, buyer authorization rate, supplier response rate, bids per
tender, award rate, average transaction value, time to first transaction,
repeat buyer rate.

**Financial:** awarded GMV, earned revenue, collected revenue, revenue
per transaction, agent cost per verified opportunity, cost per completed
transaction, human operating time per transaction.

**Agent quality:** extraction accuracy, dedupe accuracy, match relevance,
unsupported-claim rate, successful execution rate, human correction rate,
mean execution cost.

The primary north star is **completed revenue-generating transactions**.
