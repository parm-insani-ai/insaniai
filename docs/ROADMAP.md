# Insani — Implementation Roadmap

**Last updated:** 2026-11-27

Eight phases. Each has an acceptance criteria list in `docs/TESTING.md`.

## Phase 1 — Foundation (in progress)

Build:

- [x] Monorepo structure under `/apps` and `/packages`
- [x] Documentation: product, architecture, DB, agents, security
- [ ] Database schema + initial Alembic migration
- [ ] FastAPI app shell (`apps/api`) with auth, RBAC, structured logging
- [ ] Next.js app shell (`apps/web`) with sidebar nav + 10 blank pages
- [ ] Durable job queue (Redis + dramatiq/RQ — decision in `DECISIONS.md`)
- [ ] Agent execution framework (base class, context, tool registry)
- [ ] Approval framework (table + API + UI inbox)
- [ ] Source + evidence tracking
- [ ] Mock adapters for discovery, email, geocoding
- [ ] Seed script with 10 realistic fictional developments, 25 companies

Exit test: operator signs in, runs a mock discovery job, sees evidence.

## Phase 2 — Autonomous market discovery

- Development Discovery Agent against HRM mock adapter (then live)
- Business Discovery Agent against NS construction association mock
- Dedup and entity resolution
- Developments page (table + map) and Companies page

Exit: agents ingest without duplicates; every fact has evidence.

## Phase 3 — Opportunity generation

- Market Intelligence Agent, Opportunity Origination Agent,
  Opportunity Matching Agent
- Configurable matching weights
- Opportunity Command Center (Kanban + table)
- Opportunity detail page

Exit: discovered developments produce ranked matches with evidence.

## Phase 4 — Commercial activation

- Business Development Agent with consent + approval gates
- Communication drafts, inbound reply handling
- Approval center (first consequential external action surface)

Exit: no outbound message leaves the system without an approval record.

## Phase 5 — Procurement execution

- Procurement Agent
- RFP/RFQ editor + buyer approval pages
- Signed supplier invitation links + bid portal
- Clarification workflows

Exit: a buyer can approve a tender; suppliers submit without accounts;
bid confidentiality holds row-by-row.

## Phase 6 — Transaction monetization

- Bid Evaluation Agent + comparison matrix UI
- Award recording
- Fee agreement entity
- Revenue dashboard (earned vs invoiced vs collected)

Exit: a full workflow from discovered development to `fee_earned`
transitions cleanly with audit trail.

## Phase 7 — Marketplace expansion

Activate materials procurement and equipment rentals as additional
categories on the **same** engine. Only category trees, matching
features, and UI filters change.

Exit: all three marketplaces list opportunities in one Command Center,
filterable by marketplace.

## Phase 8 — Production readiness

- Automated integration + E2E tests (pytest + Playwright)
- Agent evaluation suites
- Security review and permission tests
- Monitoring, alerting, backups
- Deployment pipeline (containers + managed Postgres)
- Operator documentation

Exit: single operator can run the system end-to-end and track revenue.
