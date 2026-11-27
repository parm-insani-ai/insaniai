# Insani

Agentic construction commerce marketplace.

Insani autonomously discovers construction developments, identifies
procurement requirements, finds qualified businesses, matches both parties,
and facilitates transactions — without requiring either side to register
first.

**V1 market:** Halifax Regional Municipality, Nova Scotia.

**V1 user:** Insani operators (internal). External participants interact
through email, phone, and secure transaction-specific links.

## Marketplaces

- **Subcontracting** — developers and GCs ↔ specialty subcontractors
- **Materials procurement** — contractors ↔ suppliers
- **Equipment rentals** — contractors ↔ rental providers

The subcontracting marketplace ships first. Materials and equipment
activate as extensions of the same transaction engine.

## Architecture (five shared layers)

1. **Data ingestion & market intelligence**
2. **Construction knowledge graph** (companies, developments, contacts,
   opportunities)
3. **Autonomous agent orchestration** (9 agents, see `docs/AGENTS.md`)
4. **Marketplace matching & transaction management**
5. **Internal operator interface**

## Stack

| Layer     | Technology                                   |
| --------- | -------------------------------------------- |
| Frontend  | Next.js, TypeScript, Tailwind, shadcn/ui     |
| Backend   | Python, FastAPI, SQLAlchemy, Pydantic        |
| Database  | PostgreSQL + PostGIS + pgvector              |
| Jobs      | Redis + durable background workers           |
| Storage   | S3-compatible object storage                 |
| AI        | Model-provider abstraction (Anthropic first) |

## Documentation

| Doc                                   | Purpose                                     |
| ------------------------------------- | ------------------------------------------- |
| [CLAUDE.md](CLAUDE.md)                | Working rules for Claude Code               |
| [docs/PRODUCT.md](docs/PRODUCT.md)    | Product spec — vision, scope, principles    |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System design and service boundaries |
| [docs/DATABASE.md](docs/DATABASE.md)  | Entities and relationships                  |
| [docs/AGENTS.md](docs/AGENTS.md)      | Agent contracts and structured I/O          |
| [docs/SECURITY.md](docs/SECURITY.md)  | AuthZ, consent, audit, approvals            |
| [docs/ROADMAP.md](docs/ROADMAP.md)    | 8-phase implementation plan                 |
| [docs/DECISIONS.md](docs/DECISIONS.md)| Architecture decision records               |
| [docs/TESTING.md](docs/TESTING.md)    | Test strategy and acceptance criteria       |
| [TASKS.md](TASKS.md)                  | Current backlog                             |

## Current status

**Phase 1 (Foundation)** — in progress. See `docs/ROADMAP.md` for details.

The legacy construction AI copilot under `insani-backend/` and
`insani-project/` is retained only until the new stack replaces it. No
new features should be added there.

## License

Proprietary. All rights reserved.
