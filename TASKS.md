# Insani — Task Backlog

**Last updated:** 2026-11-27

Status codes: `[ ]` todo · `[~]` in progress · `[x]` done and verified ·
`[!]` blocked. An item is `[x]` only when it has been run and tested.

## Phase 1 — Foundation (complete)

### Verified by automated tests (`cd apps/api && pytest`, 25 tests)

- [x] Operator auth: one-time bootstrap, login, rotating single-use
      refresh tokens, logout; no public signup
- [x] Role checks: read-only cannot write; only admin/operator approve;
      only admin manages users and the emergency stop
- [x] Every `/v1` route except the auth entry points rejects anonymous calls
- [x] Tenant isolation across developments, companies, evidence,
      opportunities, agent runs and approvals
- [x] Development and business discovery agents over mock adapters:
      rows created, one evidence row per field per source, re-running
      creates no duplicates
- [x] Agent run queue: idempotency keys, input validation, retry then
      fail, rollback of a failed run's writes, emergency stop
- [x] An agent cannot call a tool it was not granted
- [x] `DISCOVERY_MOCK=false` fails the run loudly instead of silently
      using mock data
- [x] Approval gate: approve executes and resumes the run; reject cancels
      it; expired, already-decided, handler-less and external (while
      disabled) actions are refused
- [x] Opportunity state machine: no skipped stages; tender issuance
      refused without a buyer-approved procurement event

### Verified by running it

- [x] `alembic upgrade head` on an empty database; `alembic check`
      reports no drift
- [x] API, worker and web console started together; browser walkthrough
      of setup, discovery, evidence drawer, company detail, opportunity
      create and transition, approve, emergency stop, sign-out
- [x] `npm run typecheck` and `npm run build`
- [x] `python -m insani_api.seed`

### Not verified / known gaps

- [!] PostGIS and pgvector: not installed in the build sandbox, not used
      by the schema yet, never exercised
- [ ] Windows run instructions in README are written but were only
      executed on Linux
- [ ] Models exist for procurement events, bids, invitations,
      transactions and revenue, but there are no endpoints or tests for
      them yet (Phases 5–6). The contract-award, fee and revenue
      prerequisites in the state machine are therefore untested.
- [ ] No web search, geocoding, email, object storage or LLM calls yet
- [ ] No frontend unit tests; the browser walkthrough is not a committed
      test suite
- [ ] shadcn/ui not adopted (ADR 009); light theme only

## Phase 2 — Market discovery (complete for developments)

### Verified by automated tests (40 tests total)

- [x] Halifax permit adapter: field mapping, paging, filters, and that
      source errors fail the run instead of being swallowed (tested
      against responses recorded from the real service)
- [x] Permit discovery: evidence per field with the right tier
      (`verified` record, `reported` value), licence attribution shown,
      re-running creates nothing new
- [x] Company import: provenance with a source URL, `inferred` and no
      evidence without one, legal-suffix variants treated as one company,
      unknown trades reported, validation, roles
- [x] Possible duplicates: same address, similar name, shared phone;
      merge keeps evidence and is not undone by the next discovery run;
      dismissed pairs are not raised again; tenant and role checks
- [x] User management: role change, deactivation revokes sessions,
      no self-lockout
- [x] Scheduled discovery: one run per agent per interval, paused
      organizations skipped
- [x] Development filters and ordering

### Verified by running it

- [x] Live discovery against Halifax Open Data through the worker:
      431 active permits ≥ $1M ingested in about 4 seconds; second run
      created 0
- [x] Both migrations on an empty database, down and up again, no drift
- [x] Browser walkthrough on a fresh database with live data: discovery,
      table paging and filters, map markers, evidence drawer, merge and
      dismiss, CSV import, user add / role change / deactivate

### Not verified / known gaps

- [!] Map background tiles (OpenStreetMap) could not load in the build
      sandbox; markers, sizing and click-through were verified, the
      street map behind them was not
- [ ] No live business source (ADR 012). Business discovery is mock only.
- [ ] Declared permit values are not sanity-checked (one house is listed
      at $775M at source). A plausibility flag belongs in Data review.
- [ ] Permits without a civic address (29 of 431) are named by permit
      number and parcel ID
- [ ] Planning applications are not ingested, so projects appear only
      once a building permit is applied for
- [ ] Windows run instructions still only executed on Linux
- [ ] No frontend unit tests; browser walkthroughs are not a committed
      suite

## Phase 3 — Opportunity generation (next)

- [ ] Market Intelligence Agent: infer trade packages per development
      from type, size and permit stage (labelled inferred, never tenders)
- [ ] Opportunity Origination and Matching agents with configurable weights
- [ ] Opportunity command centre (Kanban + table) and detail page
- [ ] Needs real companies to match against: import a list first

Phases 4–8 are summarised in `docs/ROADMAP.md`.

## Legacy retirement

- [ ] After Phase 8, archive `insani-backend/`, `insani-project/`, and
      `insani-complete/` to a `legacy/` folder. Until then the legacy
      app still runs as before.
