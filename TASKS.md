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

### Verified by automated tests (50 tests total)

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
- [x] Planning, subdivision and land use mapping; owner names, planner
      names and free text never leave the adapter
- [x] Rate-limit handling: back off, retry, then fail the run
- [x] Tender-award companies: spellings collapsed, award history as
      `verified` evidence, trades as `inferred`, possible individuals
      skipped and counted
- [x] All four Halifax sources in one run; a source of the wrong kind
      fails the run
- [x] Company name matching ignores generic trade words

### Verified by running it

- [x] Live discovery through the worker on a fresh database:
      951 Halifax projects (431 permits, 231 planning, 145 subdivisions,
      144 land use) in 13 s and 1,144 companies in 14 s; second runs
      created 0
- [x] Both migrations on an empty database, down and up again, no drift
- [x] Browser walkthrough on a fresh database with live data: discovery,
      table paging and filters, map markers, evidence drawer, merge and
      dismiss, CSV import, user add / role change / deactivate

### Not verified / known gaps

- [!] Map background tiles (OpenStreetMap) could not load in the build
      sandbox; markers, sizing and click-through were verified, the
      street map behind them was not
- [ ] Company coverage is public-tender winners only (ADR 012).
      Private-work-only firms are missing; 152 vendor names were skipped
      as possible individuals, some of which are real businesses.
- [ ] Companies have no location, contact details or website: the award
      data has none. Trades are guesses for 726 of 1,144 and absent for
      the rest.
- [ ] 326 possible duplicates wait in Data review on a fresh load (122
      project links, 204 company spellings). There is no bulk action yet.
- [ ] A site's planning file, land use approval and permit are separate
      records until linked by hand
- [ ] Declared permit values are not sanity-checked (one house is listed
      at $775M at source). A plausibility flag belongs in Data review.
- [ ] Permits without a civic address (29 of 431) are named by permit
      number and parcel ID
- [ ] Provincial and federal projects and open tenders are not ingested
- [ ] Windows run instructions still only executed on Linux
- [ ] No frontend unit tests; browser walkthroughs are not a committed
      suite

## Company research (built, not yet proven live)

### Verified by automated tests (59 tests total), with the model call scripted

- [x] Request sent to Claude: model, web search and fetch tools, strict
      report schema, refusal fallback, no forced tool choice
- [x] Only facts whose source page the search tools returned are stored;
      malformed values, personal email addresses and unsourced trades
      are rejected; a low-confidence match stores nothing
- [x] Existing values are not overwritten; trades from pages are
      `reported`, from tender history `inferred`
- [x] A run stops at the dollar cap without half-finished companies;
      finished lookups survive a later failure
- [x] Without an API key the run fails with a clear message
- [x] One-company research endpoint; roles and tenant checks

### Not verified

- [!] **Never run against the real Anthropic API.** No key was available
      where this was built. The first live run may reveal a request the
      API rejects, and will give the first real cost per company.
- [ ] Cost per company is an estimate. Researching every company on the
      default model could cost a few hundred dollars; measure on a small
      batch first.
- [ ] How often the model finds the right company, and how often its
      facts are right, is unmeasured. Spot-check the first batch by hand.
- [ ] The Anthropic organization must have web search enabled in the
      Console, or lookups will fail.

## Phase 3 — Opportunity generation (next)

- [ ] Market Intelligence Agent: infer trade packages per development
      from type, size and permit stage (labelled inferred, never tenders)
- [ ] Opportunity Origination and Matching agents with configurable weights
- [ ] Opportunity command centre (Kanban + table) and detail page

Phases 4–8 are summarised in `docs/ROADMAP.md`.

## Legacy retirement

- [ ] After Phase 8, archive `insani-backend/`, `insani-project/`, and
      `insani-complete/` to a `legacy/` folder. Until then the legacy
      app still runs as before.
