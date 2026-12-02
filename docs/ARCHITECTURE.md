# Mardana — Architecture

**Last updated:** 2026-11-27

## Five shared layers

```
┌─────────────────────────────────────────────────────────────┐
│ Layer 5 — Internal operator interface (Next.js web app)     │
├─────────────────────────────────────────────────────────────┤
│ Layer 4 — Marketplace matching & transaction management     │
│          (opportunities, procurement events, bids, awards)  │
├─────────────────────────────────────────────────────────────┤
│ Layer 3 — Autonomous agent orchestration                    │
│          (9 agents, durable jobs, approval gates)           │
├─────────────────────────────────────────────────────────────┤
│ Layer 2 — Construction knowledge graph                      │
│          (companies, developments, contacts, evidence)      │
├─────────────────────────────────────────────────────────────┤
│ Layer 1 — Data ingestion & market intelligence              │
│          (adapters, sources, evidence tracking)             │
└─────────────────────────────────────────────────────────────┘
```

Every marketplace (subcontracting, materials, equipment) uses the same
layers 1–4 with category-specific attributes and matching rules bolted on.

## Service boundaries

```
apps/api/insani_api
├── core/           Config, logging, auth, security, RBAC
├── models/         SQLAlchemy ORM entities
├── schemas/        Pydantic I/O schemas (API) + agent I/O schemas
├── routers/        FastAPI routes (one file per resource)
├── services/       Business logic (opportunity_service, revenue_service…)
├── agents/         Agent implementations (one file per agent)
├── adapters/       External integrations (discovery, email, docs)
├── workers/        Durable job runners (dramatiq / RQ / celery TBD)
└── main.py         FastAPI app assembly
```

Agents call services, services call models. Agents never touch models or
emit raw SQL.

## Adapters

Adapters wrap all third-party integration. They are **swappable at
configuration time**. A mock adapter must exist for every live adapter so
tests and local development work without paid API keys.

| Adapter category | Live example                 | Mock                     |
| ---------------- | ---------------------------- | ------------------------ |
| Web search       | Tavily / Serper              | Fixture JSON             |
| Geocoding        | Mapbox / Google              | Hard-coded Halifax grid  |
| Permit data      | HRM open-data CSV            | Static CSV               |
| Email send       | Postmark / Resend            | Writes to dev inbox file |
| Document parse   | Reuses legacy pdfplumber     | Pass-through text        |

No third-party credentials are hardcoded; all live in `.env` with an
example checked in at `.env.example`.

## Opportunity state machine

```
discovered → researched → matched → pending_verification
   → buyer_contacted → supplier_interest_confirmed
   → demand_verified → buyer_authorization_obtained
   → procurement_preparation → tender_issued → bids_received
   → evaluation_completed → award_pending → contract_awarded
   → fee_earned → fee_invoiced → revenue_collected

Terminal / inactive: on_hold, disqualified, lost, cancelled, expired
```

Transition prerequisites (enforced deterministically in Python, **never**
by the LLM):

| Transition                        | Prerequisite                                                     |
| --------------------------------- | ---------------------------------------------------------------- |
| → `tender_issued`                 | Buyer authorization recorded **and** approved tender package     |
| → `contract_awarded`              | Recorded buyer award decision referencing a winning bid          |
| → `fee_earned`                    | Signed fee agreement **and** contractual conditions satisfied    |
| → `revenue_collected`             | Confirmed payment (adapter or operator entry)                    |

The state machine lives in `services/opportunity_state.py`. All
transitions emit an `audit_log` row.

## Agent orchestration

Each agent is a class that inherits `agents/base.py::Agent`:

```python
class Agent:
    name: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]

    async def run(self, ctx: AgentContext, inputs: BaseModel) -> BaseModel: ...
```

`AgentContext` exposes:

- `tool(name)` → bounded tool functions (search, fetch, geocode…)
- `source(url, snippet)` → persist a source row + evidence row
- `propose(action)` → queue an approval request
- `log(**kv)` → structlog binding with agent + task IDs

Agents **cannot** import `models.` or call `db.execute`. They only use
services via tool wrappers.

Job execution:

- Each agent invocation becomes an `agent_runs` row.
- The job queue is durable; crashes retry idempotently with the
  `idempotency_key` supplied by the caller.
- Per-run budget: wall-clock seconds, token count, dollar cost. Breaching
  any cap aborts the run with status `budget_exceeded`.

## Approval framework

Every consequential external action is modelled as an `approval_requests`
row: outbound email, RFP issuance, fee agreement recording, award
recording, tender amendment.

Approval metadata:

- Proposed action (JSON)
- Supporting evidence (source rows, evidence rows)
- Affected external parties
- Risk flags
- Operator signoff (user_id + timestamp)
- Automatic expiry (default 7 days)

Only after the row is `approved` does the executing service perform the
side effect. The audit log records the approver and the resulting action.

## Security

See `docs/SECURITY.md` for the full policy. Headlines:

- Role-based access control, organization-level data isolation
- TLS everywhere, secrets in environment variables
- Document URLs are signed, short-lived
- Bid confidentiality enforced at the row level — a bidder can only read
  their own bid until the buyer records an award
- All outbound communications pass through a consent + suppression gate
  before the approval gate

## Technology choices

See `docs/DECISIONS.md` for rationale.

- Python 3.12, FastAPI, SQLAlchemy 2.x, Alembic, Pydantic v2
- PostgreSQL 16 with PostGIS, pgvector
- Redis (job queue broker + rate-limit counters)
- Next.js 15, TypeScript, Tailwind, shadcn/ui, TanStack Table, Recharts
- Docker Compose for local dev; production target is a managed Postgres
  + containerized app services
