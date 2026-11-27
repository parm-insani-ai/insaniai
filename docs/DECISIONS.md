# Insani — Architecture Decision Records

**Last updated:** 2026-11-27

Each decision captures context, options, choice, and consequences. New
decisions get a new numbered section.

## ADR 001 — Separate new stack under /apps, keep legacy intact

- **Date:** 2026-11-27
- **Status:** Accepted
- **Context:** The repo already contains a working construction AI copilot
  (`insani-backend/`, `insani-project/`). The new product is a different
  product (agentic marketplace).
- **Options considered:**
  1. Delete legacy, write fresh.
  2. Add new code on top of legacy.
  3. Build new stack in parallel under `/apps`, retire legacy when the
     new stack ships.
- **Decision:** Option 3. The legacy app keeps running for the user and
  nothing is thrown away; the new product is built cleanly without
  entanglement. Legacy retires after Phase 8.
- **Consequences:** two build systems for a while; a clear migration
  moment; no risk of silently inheriting legacy constraints.

## ADR 002 — Python/FastAPI + Next.js split

- **Date:** 2026-11-27
- **Status:** Accepted
- **Context:** Backend has agents (Python-friendly), DB (SQLAlchemy),
  heavy document processing. Frontend is a data-dense operator UI.
- **Decision:** Python 3.12 + FastAPI + SQLAlchemy 2.x on backend;
  Next.js 15 + TypeScript + Tailwind + shadcn/ui on frontend.
- **Consequences:** two languages. Mitigated by `packages/shared-types`
  generated from backend Pydantic schemas.

## ADR 003 — PostgreSQL only, no dedicated graph DB in V1

- **Date:** 2026-11-27
- **Status:** Accepted
- **Context:** Spec names "construction knowledge graph" but the
  relationships are predominantly relational (companies, developments,
  participants, roles). PostGIS and pgvector cover spatial and semantic
  queries.
- **Decision:** PostgreSQL + PostGIS + pgvector only in V1. Revisit if
  graph traversal queries dominate latency.
- **Consequences:** no Neo4j operational burden; multi-hop queries use
  recursive CTEs.

## ADR 004 — Agents never touch the ORM

- **Date:** 2026-11-27
- **Status:** Accepted
- **Context:** Letting agents call SQL or ORM makes auditability,
  authorization, and testing impossible.
- **Decision:** Agents only invoke bounded tool functions registered on
  `AgentContext`. Those tools call services. Services call models.
- **Consequences:** more code (tool wrappers) but a clean seam for
  permissioning and mock testing.

## ADR 005 — No public external registration in V1

- **Date:** 2026-11-27
- **Status:** Accepted (spec requirement)
- **Context:** The spec is emphatic: value accrues before onboarding.
- **Decision:** External participants interact via email + signed
  URLs. No public signup. The "/signup" path exists only for internal
  operators.
- **Consequences:** must maintain a fast, high-quality signed-URL system
  (see Phase 5) and keep it audited.

## ADR 006 — Approval gate is the only path for external side effects

- **Date:** 2026-11-27
- **Status:** Accepted
- **Context:** Agents will draft many messages, tender packages, awards.
- **Decision:** Every side-effect action is an `approval_requests` row
  first. Side-effect services refuse to execute without an
  `approved_by` user id.
- **Consequences:** more ceremony on each release of agent capability,
  but a single, observable choke point.

## ADR 007 — Job queue choice (deferred)

- **Date:** 2026-11-27
- **Status:** Open
- **Options:** dramatiq, RQ, Celery, custom Postgres-backed queue.
- **Pending:** evaluate against Phase 1 exit criteria. Default to
  dramatiq unless it proves awkward for long-running agent jobs with
  external HTTP dependencies.
