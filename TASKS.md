# Insani — Task Backlog

**Last updated:** 2026-11-27

Status codes: `[ ]` todo · `[~]` in progress · `[x]` done · `[!]` blocked.

## Phase 1 — Foundation

### Documentation (this turn)

- [x] CLAUDE.md
- [x] README.md
- [x] docs/PRODUCT.md
- [x] docs/ARCHITECTURE.md
- [x] docs/DATABASE.md
- [x] docs/AGENTS.md
- [x] docs/SECURITY.md
- [x] docs/ROADMAP.md
- [x] docs/DECISIONS.md
- [x] docs/TESTING.md
- [x] TASKS.md
- [x] .env.example

### Backend scaffolding (this turn)

- [x] apps/api package skeleton + __init__ files
- [x] apps/api/requirements.txt
- [x] apps/api/insani_api/core/config.py
- [x] apps/api/insani_api/core/db.py (async SQLAlchemy engine)
- [x] apps/api/insani_api/models (all entities from docs/DATABASE.md)
- [x] apps/api/insani_api/schemas (Pydantic schemas for agents + API)
- [x] apps/api/insani_api/agents/base.py (Agent base + context + tools)
- [x] apps/api/insani_api/services/opportunity_state.py (state machine)
- [x] apps/api/insani_api/services/approval_service.py
- [x] apps/api/insani_api/adapters/* (mock implementations)
- [x] apps/api/insani_api/main.py (FastAPI app shell with /health)
- [x] alembic.ini + env.py (not yet an autogen migration)

### Backend next (next session)

- [ ] Autogenerate initial Alembic migration
- [ ] Auth (operator-only): signup, login, refresh, me
- [ ] RBAC dependencies for FastAPI routes
- [ ] Routers: organizations, users, developments, companies,
      opportunities, approvals, agent_runs
- [ ] Durable job queue wiring (ADR 007)
- [ ] Agent registry + worker loop
- [ ] Noop sample agent that exercises the approval pipeline end-to-end
- [ ] pytest fixtures (postgres container, httpx.AsyncClient)

### Frontend scaffolding (next session)

- [ ] apps/web/package.json (Next.js 15 + TS + Tailwind + shadcn)
- [ ] App shell with sidebar nav and 10 placeholder pages
- [ ] API client with auth
- [ ] shadcn components initialized (button, table, dialog, toast)
- [ ] Theme (dark + light, financial-terminal density)

## Later phases

Phases 2–8 are summarised in `docs/ROADMAP.md`; each ships its own task
section here when work starts.

## Legacy retirement

- [ ] When Phase 1 FastAPI is running end-to-end, point the user at
      `apps/api` and `apps/web` instead of the legacy ports.
- [ ] After Phase 8, archive `insani-backend/`, `insani-project/`, and
      `insani-complete/` to a `legacy/` folder.
