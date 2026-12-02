# Mardana

Agentic construction commerce marketplace.

Mardana autonomously discovers construction developments, identifies
procurement requirements, finds qualified businesses, matches both parties,
and facilitates transactions — without requiring either side to register
first.

**V1 market:** Halifax Regional Municipality, Nova Scotia.

**V1 user:** Mardana operators (internal). External participants interact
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

**Phase 1 (Foundation)** — complete. See `TASKS.md` for what is verified
and what is not, and `docs/ROADMAP.md` for what comes next.

**All eight roadmap phases are built to some degree.** `TASKS.md` lists, phase by phase, what is tested, what was only run by hand, and what is not done. `docs/OPERATIONS.md` is the operator guide.

**Phase 2 (Market discovery)** — complete for developments.

- **Developments are real**: about 950 active Halifax projects (building
  permits ≥ $1M, planning applications, subdivisions, land use
  approvals) read live from Halifax Open Data. Contains information
  licenced under the Open Government Licence—Halifax.
- **Companies are real**: about 1,100 firms that won public construction
  tenders in Nova Scotia in the last five years. Contains information
  licensed under the Open Government Licence – Nova Scotia. Firms that
  only do private work are not covered; import those as a CSV.
- No LLM call or outbound email is wired up yet.

## Running locally

You need Python 3.11+, Node 20+, and PostgreSQL 16.

One-time database setup (in `psql` as the postgres superuser):

```sql
CREATE ROLE insani LOGIN PASSWORD 'insani';
CREATE DATABASE insani OWNER insani;
CREATE DATABASE insani_test OWNER insani;   -- only needed to run tests
```

Then three terminals (Windows PowerShell shown):

```powershell
# 1. API
cd apps\api
python -m venv .venv ; .\.venv\Scripts\Activate
pip install -r requirements.txt
alembic upgrade head
uvicorn insani_api.main:app --port 8000

# 2. Agent worker
cd apps\api ; .\.venv\Scripts\Activate
python -m insani_api.workers.runner

# 3. Web console
cd apps\web
npm install
npm run dev
```

Open http://localhost:3000. The first visit asks you to create the
administrator account. Then open **Agents** and queue a development
discovery run and a business discovery run. The API machine needs
internet access to `services2.arcgis.com` and `data.novascotia.ca`.

After pulling new code, run `alembic upgrade head` again before starting
the API.

**Company research (optional).** To let the app look companies up on the
web with Claude, create `apps/api/.env` containing one line,
`ANTHROPIC_API_KEY=<your key>`, then restart the API and the worker.
Research runs are started from **Agents** and capped at $2 per run by
default. This feature has not yet been run against the live API.

Stop the legacy app first if it is running: it uses the same ports
(8000 and 3000).

The legacy construction AI copilot under `insani-backend/` and
`insani-project/` is retained only until the new stack replaces it. No
new features should be added there.

## License

Proprietary. All rights reserved.
