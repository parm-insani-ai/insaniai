# Mardana — Implementation Roadmap

**Last updated:** 2026-11-27

Eight phases. Each has an acceptance criteria list in `docs/TESTING.md`.

## Phase 1 — Foundation (complete)

- [x] Monorepo structure under `/apps` and `/packages`
- [x] Documentation: product, architecture, DB, agents, security
- [x] Database schema + Alembic migrations
- [x] FastAPI app (`apps/api`) with auth, RBAC, structured logging
- [x] Next.js operator console (`apps/web`)
- [x] Durable job queue (Postgres-backed, ADR 007)
- [x] Agent execution framework (base class, context, granted tools)
- [x] Approval framework (table + API + inbox)
- [x] Source + evidence tracking
- [x] Mock adapters for discovery and email
- [x] Seed command (5 mock developments, 5 mock companies)

## Phase 2 — Autonomous market discovery (complete, with gaps below)

- [x] Development Discovery against live Halifax building permits
      (Open Government Licence – Halifax), plus the mock adapter
- [x] Scheduled discovery from the worker (`DISCOVERY_INTERVAL_HOURS`)
- [x] Entity resolution: identity keys at ingest, possible-duplicate
      review with merge and dismiss
- [x] Operator company import (CSV) with provenance
- [x] Developments page (table, filters, map) and Companies page
- [x] User management
- [x] Pre-permit pipeline: planning applications, subdivisions and land
      use approvals (ADR 013)
- [x] Live business source: public construction tender winners (ADR 012)
- [ ] Private-work-only contractors (no open source; import, or a paid
      or permission-based source)
- [ ] Provincial and federal projects, and open (not yet awarded) tenders
- [ ] LLM extraction for unstructured sources (not needed for permits)

Exit: agents ingest without duplicates; every fact has evidence.

## Phase 3 — Opportunity generation (complete)

- [x] Market Intelligence + Origination: trade packages inferred per
      development, one opportunity each (ADR 016)
- [x] Opportunity Matching with configurable weights
- [x] Company research with Claude (ADR 015)
- [x] Opportunity command centre (board + table) and detail page
- [x] Market intelligence page: inferred demand against known supply
- [ ] Timing windows for packages (no schedule data yet)
- [ ] Linking a site's planning file and permit automatically

Exit: discovered developments produce ranked matches with evidence.

## Phase 4 — Commercial activation (complete, without system sending)

- [x] Contacts and consent records; suppression and unsubscribe
- [x] Business Development agent drafting behind consent and approval
- [x] Outreach list with manual send record and reply logging
- [ ] An email provider (needs a provider account and the operator's
      CASL decision; `EXTERNAL_ACTIONS_ENABLED` stays false until then)
- [ ] Inbound reply handling from a mailbox
- [ ] Buyer-side outreach screen and developer contacts

Exit: no outbound message leaves the system without an approval record.

## Phase 5 — Procurement execution (complete)

- [x] Request for quotes with buyer sign-off by secure link
- [x] Supplier invitations, sealed bids and questions by secure link
- [x] Bid confidentiality between suppliers
- [ ] File attachments and versioned addenda (needs object storage)

## Phase 6 — Transaction monetization (complete)

- [x] Bid comparison (Agent 08) and comparison table
- [x] Award recording with a second approval
- [x] Fee agreement and earned / invoiced / collected tracking
- [x] Revenue page with three separate totals

## Phase 7 — Marketplace expansion (complete; supplier data is thin)

- [x] Material and equipment packages inferred per development
- [x] Subcontracting, Materials and Equipment views of one command centre
- [x] Supplier source from public supply awards (ADR 019)
- [ ] A real supplier directory for materials and equipment hire

## Phase 8 — Production readiness (partly complete)

- [x] Automated tests: 86 backend tests; a committed browser smoke test
- [x] Security review and permission tests; dependency scans clean
- [x] Monitoring: status endpoint and in-console alerts
- [x] Backups: scripts, with a restore proven on a fresh database
- [x] Operator documentation (`docs/OPERATIONS.md`)
- [ ] Deployment: container and compose files are written but have never
      been built or run
- [ ] Alert delivery outside the console (email or pager)
- [ ] Agent evaluation suites (accuracy of research and drafting against
      known answers); needs a labelled sample and live model runs
- [ ] Continuous integration running the tests on every push
- [ ] Independent security review

Exit: single operator can run the system end-to-end and track revenue.
On one computer, with mock or live open data, this is met. Hosted for
outside parties, it is not yet.
