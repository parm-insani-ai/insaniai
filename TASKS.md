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
- [ ] Mock adapters only: no live HRM data, web search, geocoding,
      email, object storage or LLM calls
- [ ] No frontend unit tests; the browser walkthrough is not a committed
      test suite
- [ ] No user management or settings screen (API exists for users)
- [ ] shadcn/ui not adopted (ADR 009); light theme only

## Phase 2 — Market discovery (next)

- [ ] Live development source adapter (HRM open data: confirm licence
      and terms before fetching)
- [ ] Live business source adapter
- [ ] LLM extraction with structured output and evidence spans
- [ ] Entity resolution beyond exact name/address match
- [ ] Review queue for low-confidence records
- [ ] Settings and user management screens

Phases 3–8 are summarised in `docs/ROADMAP.md`.

## Legacy retirement

- [ ] After Phase 8, archive `insani-backend/`, `insani-project/`, and
      `insani-complete/` to a `legacy/` folder. Until then the legacy
      app still runs as before.
